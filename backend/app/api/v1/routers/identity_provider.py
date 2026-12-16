from typing import Annotated

from fastapi import APIRouter, Depends, Security, status

from app.api.dependencies.auth import admin_only
from app.api.dependencies.service import get_identity_service
from app.api.v1.schemas.requests.identity_provider import (
    CreateIdentityProviderRequest,
    IdentityProviderListQuery,
    ProviderID,
)
from app.api.v1.schemas.responses.identity_provider import (
    IdentityProviderDetailResponse,
    IdentityProviderListResponse,
    IdentityProviderResponse,
)
from app.containers.provider_config import LDAPConfig, LDAPConfigPatch, OIDCConfig, ProviderUpdate, SAMLConfig
from app.service.identity_service import IdentityService

router = APIRouter(prefix="/v1/identity-providers", tags=["identity-provider"], dependencies=[Security(admin_only)])
IdentityServiceDep = Annotated[IdentityService, Depends(get_identity_service)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_provider(
    body: CreateIdentityProviderRequest, identity_service: IdentityServiceDep
) -> IdentityProviderResponse:
    provider = await identity_service.create_provider(
        provider_id=body.id, name=body.name, enabled=body.enabled, config=body.config, secret=body.secret
    )
    return IdentityProviderResponse.model_validate(provider)


@router.get("")
async def get_providers(
    query: Annotated[IdentityProviderListQuery, Depends()], identity_service: IdentityServiceDep
) -> IdentityProviderListResponse:
    providers, count = await identity_service.get_providers(
        limit=query.limit, offset=query.offset, sort_order=query.sort_order
    )
    return IdentityProviderListResponse(
        data=[IdentityProviderResponse.model_validate(item) for item in providers], count=count
    )


@router.get("/{provider_id}")
async def get_provider(provider_id: ProviderID, identity_service: IdentityServiceDep) -> IdentityProviderDetailResponse:
    provider, has_linked_accounts = await identity_service.get_provider(provider_id)
    return IdentityProviderDetailResponse(
        id=provider.id,
        protocol=provider.protocol,
        name=provider.name,
        enabled=provider.enabled,
        config=provider.config,
        has_linked_accounts=has_linked_accounts,
    )


@router.patch("/{provider_id}")
async def update_provider(
    provider_id: ProviderID,
    body: ProviderUpdate,
    identity_service: IdentityServiceDep,
) -> IdentityProviderResponse:
    provider = await identity_service.update_provider(provider_id, body)
    return IdentityProviderResponse.model_validate(provider)


@router.put("/{provider_id}/config")
async def replace_provider_config(
    provider_id: ProviderID,
    body: LDAPConfig | OIDCConfig | SAMLConfig,
    identity_service: IdentityServiceDep,
) -> IdentityProviderResponse:
    provider = await identity_service.replace_provider_config(provider_id, body)
    return IdentityProviderResponse.model_validate(provider)


@router.patch("/{provider_id}/config")
async def patch_provider_config(
    provider_id: ProviderID,
    body: LDAPConfigPatch,
    identity_service: IdentityServiceDep,
) -> IdentityProviderResponse:
    provider = await identity_service.patch_ldap_config(provider_id, body)
    return IdentityProviderResponse.model_validate(provider)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(provider_id: ProviderID, identity_service: IdentityServiceDep) -> None:
    await identity_service.delete_provider(provider_id)
