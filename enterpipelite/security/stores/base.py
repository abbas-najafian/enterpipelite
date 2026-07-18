from __future__ import annotations

from abc import ABC, abstractmethod

from enterpipelite.security.lifecycle import SecurityComponent
from enterpipelite.security.models import Consumer, ConsumerCredential, Credential


class ConsumerStore(SecurityComponent, ABC):
    """Read-only contract for consumers and their authentication credentials."""

    @abstractmethod
    async def get_consumer(self, consumer_id: str) -> Consumer | None:
        raise NotImplementedError

    @abstractmethod
    async def get_credential(self, kind: str, identifier: str) -> ConsumerCredential | None:
        raise NotImplementedError


class MutableConsumerStore(ConsumerStore, ABC):
    """Consumer store that supports provisioning and credential rotation."""

    @abstractmethod
    async def upsert_consumer(self, consumer: Consumer) -> None:
        raise NotImplementedError

    @abstractmethod
    async def put_credential(self, credential: Credential) -> None:
        raise NotImplementedError

    @abstractmethod
    async def revoke_credential(self, credential_id: str) -> None:
        raise NotImplementedError

    async def save_consumer(self, consumer: Consumer) -> None:
        """Compatibility alias for upsert_consumer."""

        await self.upsert_consumer(consumer)

    async def save_credential(self, consumer_id: str, credential: Credential) -> None:
        """Compatibility alias for put_credential."""

        if credential.consumer_id and credential.consumer_id != consumer_id:
            raise ValueError("Credential consumer_id does not match consumer_id")
        if not credential.consumer_id:
            credential = Credential(
                id=credential.id,
                consumer_id=consumer_id,
                kind=credential.kind,
                digest=credential.digest,
                status=credential.status,
                scopes=credential.scopes,
                not_before=credential.not_before,
                expires_at=credential.expires_at,
                metadata=credential.metadata,
            )
        await self.put_credential(credential)
