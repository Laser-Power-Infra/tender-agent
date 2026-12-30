import json
import logging
import os

import pika
from pydantic import ValidationError

from lib.core.config import settings
from lib.core.webhook_dispatch import client_id_from, job_events
from worker.schema.job import IntelligenceJob

# a trial worker listens on a queue of its own (compose.trial.yml), so it takes nothing from the running ones
INTELLIGENCE_QUEUE = os.getenv("INTELLIGENCE_QUEUE") or "agent:intelligence"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")

logger = logging.getLogger(__name__)


def connect_rabbitmq() -> pika.BlockingConnection:
    url = settings.rabbitmq_url
    sep = "&" if "?" in url else "?"
    if "heartbeat" not in url:
        url = f"{url}{sep}heartbeat=600&blocked_connection_timeout=600"
    parameters = pika.URLParameters(url)
    parameters.heartbeat = 600
    parameters.blocked_connection_timeout = 600
    return pika.BlockingConnection(parameters)


def _safe_ack_nack(ch, method, ack: bool):
    try:
        if ch.is_open:
            if ack:
                ch.basic_ack(delivery_tag=method.delivery_tag)
            else:
                ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
        else:
            logger.warning("Channel closed, skip %s delivery_tag=%s", "ack" if ack else "nack", method.delivery_tag)
    except Exception as e:
        logger.warning("Ack/nack failed (connection lost) delivery_tag=%s error=%s", method.delivery_tag, e)


_graph = None  # ponytail: singleton, graph compile once


def get_graph():
    global _graph
    if _graph is None:
        from agents.intelligence.graph import build_intelligence_graph

        _graph = build_intelligence_graph()
    return _graph


def _trace_config(reference_no: str) -> dict | None:
    """Langfuse trace per job; nested graph/LLM calls attach through langchain's run context."""
    if not settings.langfuse_enabled:
        return None
    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler

    # registers the default client once; CallbackHandler() and get_client() reuse it
    Langfuse(public_key=settings.langfuse_public_key, secret_key=settings.langfuse_secret_key, base_url=settings.langfuse_host)
    return {"callbacks": [CallbackHandler()], "metadata": {"langfuse_session_id": reference_no}}


def handle_message(ch, method, properties, body):
    logger.info("Received raw body=%r", body)
    try:
        payload = json.loads(body)
        logger.info("Payload parsed: %r", payload)
        with job_events(
            "intelligence.completed",
            client_id_from(payload),
            reference_no=payload.get("reference_no") or payload.get("referenceNo"),
        ) as outcome:
            job = IntelligenceJob.model_validate(payload)
            outcome.ids.update(reference_no=job.reference_no, tender_type=job.tender_type)
            logger.info("Validated job reference_no=%s tender_type=%r", job.reference_no, job.tender_type)
            # ponytail: wire 6 agents — reverse_auction, basic_details, emd_agent, gem/non_gem/common document
            graph = get_graph()
            result = graph.invoke(
                {
                    "reference_no": job.reference_no,
                    "tender_type": job.tender_type,
                    "user_query": payload.get("user_query") or payload.get("userQuery") or "",
                    "parsed_request": payload.get("parsed_request") or payload.get("parsedRequest") or {},
                },
                config=_trace_config(job.reference_no),
            )
            final = result.get("final_response") or {}
            logger.info("Intelligence done ref=%s final=%r", job.reference_no, final)
            # Partial reports count as success; the failed/degraded lists travel inside the result.
            if final.get("sections"):
                outcome.succeed(final)
            else:
                outcome.fail("; ".join(map(str, result.get("errors") or [])) or "no sections produced", final or None)
        _safe_ack_nack(ch, method, ack=True)
        if settings.langfuse_enabled:
            from langfuse import get_client

            get_client().flush()
    except ValidationError as e:
        logger.error("Validation failed body=%r errors=%s", body, e.errors())
        _safe_ack_nack(ch, method, ack=False)
    except Exception:
        logger.exception("Failed to process job body=%r", body)
        _safe_ack_nack(ch, method, ack=False)


def main():
    connection = connect_rabbitmq()
    channel = connection.channel()
    channel.queue_declare(queue=INTELLIGENCE_QUEUE, durable=True)
    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=INTELLIGENCE_QUEUE, on_message_callback=handle_message)
    logger.info("Connected to RabbitMQ")
    logger.info("Waititing for jobs on: %s", INTELLIGENCE_QUEUE)
    try:
        channel.start_consuming()
    except KeyboardInterrupt:
        logger.info("Stopping worker...")
        try:
            channel.stop_consuming()
        except Exception:
            pass
    finally:
        try:
            if connection.is_open:
                connection.close()
        except Exception as e:
            logger.warning("Connection close failed (already closed): %s", e)


if __name__ == "__main__":
    main()
