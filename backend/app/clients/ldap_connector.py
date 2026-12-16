import re
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from ipaddress import ip_address
from ssl import CERT_REQUIRED
from uuid import UUID

from ldap3 import BASE, NONE, SUBTREE, Connection, Entry, Server, Tls
from ldap3.core.exceptions import (
    LDAPException,
    LDAPInvalidCredentialsResult,
    LDAPNoSuchObjectResult,
    LDAPSizeLimitExceededResult,
)
from ldap3.utils.conv import escape_filter_chars
from pydantic import EmailStr, SecretStr, TypeAdapter, ValidationError
from starlette.concurrency import run_in_threadpool

from app.containers.enums import LDAPProfile
from app.containers.identity import ExternalPrincipal, LoginCredentials
from app.containers.provider_config import LDAPConfig
from app.exceptions.auth import InvalidCredentials
from app.exceptions.identity import IdentityProviderUnavailable

_DNS_HOST = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.-]*")
_email_adapter = TypeAdapter(EmailStr)


class LDAPConnector:
    async def authenticate(
        self, config: LDAPConfig, bind_password: SecretStr, credentials: LoginCredentials
    ) -> ExternalPrincipal:
        password = credentials.password.get_secret_value()
        if not password or not credentials.login:
            raise InvalidCredentials()
        return await run_in_threadpool(
            self._authenticate, config, bind_password.get_secret_value(), credentials.login, password
        )

    def _authenticate(self, config: LDAPConfig, bind_password: str, login: str, password: str) -> ExternalPrincipal:
        login_filter = f"({config.login_attribute}={escape_filter_chars(login)})"
        subject_attribute = "entryUUID"
        username_attribute = "uid"
        if config.profile is LDAPProfile.ACTIVE_DIRECTORY:
            login_filter = f"(&(objectCategory=person)(objectClass=user){login_filter})"
            subject_attribute = "objectGUID"
            username_attribute = "sAMAccountName"

        try:
            if not _DNS_HOST.fullmatch(config.host):
                ip_address(config.host)  # Accept IP addresses alongside bare DNS names.
            server = Server(
                config.host,
                port=config.port,
                use_ssl=True,
                tls=Tls(validate=CERT_REQUIRED, ca_certs_data=config.ca_certificate_pem, sni=config.host),
                get_info=NONE,
                connect_timeout=config.timeout,
            )
            with self._connection(server, config.bind_dn, bind_password, config.timeout) as directory:
                directory.search(
                    config.base_dn,
                    login_filter,
                    search_scope=SUBTREE,
                    attributes=[subject_attribute, "mail", username_attribute],
                    size_limit=2,
                    time_limit=config.timeout,
                )
                if len(directory.entries) != 1:
                    raise InvalidCredentials()
                entry = directory.entries[0]
                subject_id = self._subject(entry, subject_attribute)
                email = self._email(entry)
                usernames = entry.entry_attributes_as_dict.get(username_attribute, [])
                username = str(usernames[0]) if len(usernames) == 1 else None
                dn = entry.entry_dn

            try:
                with self._connection(server, dn, password, config.timeout) as user:
                    user.search(
                        dn,
                        "(objectClass=*)",
                        search_scope=BASE,
                        attributes=[subject_attribute],
                        time_limit=config.timeout,
                    )
                    if len(user.entries) != 1 or self._subject(user.entries[0], subject_attribute) != subject_id:
                        raise InvalidCredentials()
            except (LDAPInvalidCredentialsResult, LDAPNoSuchObjectResult):
                raise InvalidCredentials() from None
        except LDAPSizeLimitExceededResult:
            raise InvalidCredentials() from None
        except (LDAPException, OSError, ValueError):
            raise IdentityProviderUnavailable() from None

        return ExternalPrincipal(subject_id=str(subject_id), email=email, username=username)

    @staticmethod
    @contextmanager
    def _connection(server: Server, dn: str, password: str, timeout: int) -> Iterator[Connection]:
        connection = Connection(
            server, user=dn, password=password, auto_referrals=False, raise_exceptions=True, receive_timeout=timeout
        )
        try:
            if not connection.bind():
                raise IdentityProviderUnavailable()
            yield connection
        finally:
            if not connection.closed:
                with suppress(LDAPException, OSError):
                    connection.unbind()

    @staticmethod
    def _subject(entry: Entry, attribute: str) -> UUID:
        if attribute == "objectGUID":
            values = entry.entry_raw_attributes.get(attribute, [])
            if len(values) != 1:
                raise InvalidCredentials()
            return UUID(bytes_le=bytes(values[0]))

        values = entry.entry_attributes_as_dict.get(attribute, [])
        if len(values) != 1:
            raise InvalidCredentials()
        return UUID(str(values[0]))

    @staticmethod
    def _email(entry: Entry) -> str | None:
        values = entry.entry_attributes_as_dict.get("mail", [])
        if len(values) == 1:
            with suppress(ValidationError):
                return str(_email_adapter.validate_python(values[0]))
        return None
