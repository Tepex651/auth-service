from contextlib import nullcontext
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.clients.ldap_connector import LDAPConnector
from app.containers.provider_config import LDAPConfig
from app.exceptions.auth import InvalidCredentials


@pytest.mark.parametrize("same_entry", [True, False])
def test_ad_connector_compares_binary_guids_after_bind(mocker, same_entry):
    guid = UUID("00112233-4455-6677-8899-aabbccddeeff")
    raw_guid = bytes.fromhex("33221100554477668899aabbccddeeff")
    dn = "CN=Directory User,OU=Users,DC=example,DC=com"
    directory = mocker.Mock(
        entries=[
            SimpleNamespace(
                entry_dn=dn,
                entry_raw_attributes={"objectGUID": [raw_guid]},
                entry_attributes_as_dict={"mail": ["user@example.com"], "sAMAccountName": ["directory-user"]},
            )
        ]
    )
    bound_user = mocker.Mock(
        entries=[SimpleNamespace(entry_raw_attributes={"objectGUID": [raw_guid if same_entry else bytes(16)]})]
    )
    connector = LDAPConnector()
    mocker.patch.object(connector, "_connection", side_effect=[nullcontext(directory), nullcontext(bound_user)])
    config = LDAPConfig.model_validate(
        {
            "profile": "active_directory",
            "host": "dc.example.com",
            "base_dn": "DC=example,DC=com",
            "bind_dn": "CN=Reader",
        }
    )

    if same_entry:
        principal = connector._authenticate(config, "bind-secret", "user@example.com", "user-secret")
        assert principal.subject_id == str(guid)
        assert principal.username == "directory-user"
        assert principal.email == "user@example.com"
    else:
        with pytest.raises(InvalidCredentials):
            connector._authenticate(config, "bind-secret", "user@example.com", "user-secret")

    assert directory.search.call_args.args == (
        "DC=example,DC=com",
        "(&(objectCategory=person)(objectClass=user)(userPrincipalName=user@example.com))",
    )
    assert directory.search.call_args.kwargs["attributes"] == ["objectGUID", "mail", "sAMAccountName"]
    assert bound_user.search.call_args.args[0] == dn
    assert bound_user.search.call_args.kwargs["attributes"] == ["objectGUID"]
