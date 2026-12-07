from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from app.settings import RedisSettings


def create_redis_client(settings: RedisSettings) -> Redis:
    return Redis(
        host=settings.host,
        port=settings.port,
        socket_connect_timeout=0.2,
        socket_timeout=0.2,
        retry=Retry(NoBackoff(), 0),
    )
