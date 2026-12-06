from asyncio import CancelledError, Event, get_running_loop, shield
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from functools import partial
from secrets import token_urlsafe
from typing import Self

import bcrypt
from anyio import CancelScope, CapacityLimiter, CapacityLimiterStatistics, get_current_task


class SecureHasher:
    def __init__(self, bcrypt_cost: int):
        self._bcrypt_cost = bcrypt_cost

    def hash(self, secret: str) -> str:
        return bcrypt.hashpw(secret.encode(), bcrypt.gensalt(self._bcrypt_cost)).decode()

    def verify(self, secret: str, hashed: str) -> bool:
        return bcrypt.checkpw(secret.encode(), hashed.encode())


class AsyncSecureHasher:
    def __init__(
        self, hasher: SecureHasher, limiter: CapacityLimiter, executor: ThreadPoolExecutor, dummy_hash: str
    ) -> None:
        self._hasher = hasher
        self._limiter = limiter
        self._executor = executor
        self._reserved_tasks: set[int] = set()
        self.dummy_hash = dummy_hash

    @classmethod
    @asynccontextmanager
    async def create(cls, bcrypt_cost: int, concurrency: int) -> AsyncIterator[Self]:
        hasher = SecureHasher(bcrypt_cost)
        with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="bcrypt") as executor:
            dummy_hash = await get_running_loop().run_in_executor(executor, hasher.hash, token_urlsafe(32))
            yield cls(hasher, CapacityLimiter(concurrency), executor, dummy_hash)

    @asynccontextmanager
    async def reserve(self) -> AsyncIterator[None]:
        task_id = get_current_task().id
        if task_id in self._reserved_tasks:
            yield
            return

        async with self._limiter:
            self._reserved_tasks.add(task_id)
            try:
                yield
            finally:
                self._reserved_tasks.remove(task_id)

    def capacity_statistics(self) -> CapacityLimiterStatistics:
        return self._limiter.statistics()

    async def hash(self, secret: str) -> str:
        return await self._run(partial(self._hasher.hash, secret))

    async def verify(self, secret: str, hashed: str) -> bool:
        return await self._run(partial(self._hasher.verify, secret, hashed))

    async def _run[Result](self, operation: Callable[[], Result]) -> Result:
        async with self.reserve():
            worker = get_running_loop().run_in_executor(self._executor, operation)
            try:
                return await shield(worker)
            except CancelledError:
                # The thread cannot be interrupted. Keep its slot until it exits.
                finished = Event()
                worker.add_done_callback(lambda _: finished.set())
                with CancelScope(shield=True):
                    while not worker.done():
                        with suppress(CancelledError):
                            await finished.wait()
                if not worker.cancelled():
                    worker.exception()
                raise
