from uuid import uuid4
from pydantic import SecretStr
import pytest
from app.constants import Roles
from app.db.models.role import Role
from app.db.models.user import User
from app.exceptions.auth import AccountDisabled, InvalidCredentials
from app.exceptions.user import InvalidCurrentPassword, RoleNotFound, UserAlreadyExists, UserException, UserNotFound
from app.repository.role import RoleRepository
from app.repository.user import UserRepository
from app.security.hasher import AsyncSecureHasher
from app.service.user_service import UserService


@pytest.fixture
def user_repository(mocker):
    return mocker.AsyncMock(spec=UserRepository)


@pytest.fixture
def role_repository(mocker):
    return mocker.AsyncMock(spec=RoleRepository)


@pytest.fixture
def hasher(mocker):
    hasher = mocker.Mock(spec=AsyncSecureHasher)
    hasher.dummy_hash = "dummy-hash"
    return hasher


@pytest.fixture
def user_service(user_repository, role_repository, hasher) -> UserService:
    return UserService(
        user_repository=user_repository,
        role_repository=role_repository,
        hasher=hasher,
    )


################################# TEST AUTHENTICATE #################################
async def test_authenticate_success(
    user_service: UserService,
    user_repository,
    hasher,
):
    email = "testuser@test.com"
    password = "testpassword"
    hashed_password = "hashed_testpassword"

    user = User(
        id=uuid4(),
        username="username",
        email=email,
        hashed_password=hashed_password,
        active=True,
        email_confirmed=True,
    )
    hasher.verify.return_value = True
    user_repository.get_by_email.return_value = user

    authenticated_user = await user_service.authenticate(email=email, password=SecretStr(password))

    assert authenticated_user == user


async def test_authenticate_invalid_email(
    user_service: UserService,
    user_repository,
    hasher,
):
    user_repository.get_by_email.return_value = None
    hasher.verify.return_value = False

    with pytest.raises(InvalidCredentials):
        await user_service.authenticate(email="invaliduser@test.com", password=SecretStr("somepassword"))

    hasher.verify.assert_awaited_once_with("somepassword", hasher.dummy_hash)
    hasher.hash.assert_not_awaited()


async def test_authenticate_invalid_password(
    user_service: UserService,
    user_repository,
    hasher,
):
    email = "testuser@test.com"
    wrong_password = "wrongpassword"
    hashed_password = "hashed_correctpassword"

    user = User(
        id=uuid4(),
        username="username",
        email=email,
        hashed_password=hashed_password,
        active=True,
    )
    hasher.verify.side_effect = lambda secret, hashed: secret == hashed_password and hashed == hashed_password
    user_repository.get_by_email.return_value = user

    with pytest.raises(InvalidCredentials):
        await user_service.authenticate(email=email, password=SecretStr(wrong_password))


async def test_authenticate_inactive_account(
    user_service: UserService,
    user_repository,
    hasher,
):
    email = "testuser@test.com"
    password = "testpassword"
    hashed_password = "hashed_testpassword"

    user = User(
        id=uuid4(),
        username="username",
        email=email,
        hashed_password=hashed_password,
        active=False,
    )
    hasher.verify.return_value = True
    user_repository.get_by_email.return_value = user
    with pytest.raises(AccountDisabled):
        await user_service.authenticate(email=email, password=SecretStr(password))


################################# TEST CREATE USER #################################
@pytest.mark.parametrize(("role_kwargs", "expected_role"), [({}, Roles.USER), ({"role": Roles.ADMIN}, Roles.ADMIN)])
async def test_create_user_success(
    user_service: UserService,
    user_repository,
    role_repository,
    hasher,
    role_kwargs,
    expected_role,
):
    username = "newuser"
    password = "newpassword"
    email = "test@test.com"
    role_name = expected_role.value
    role = Role(
        id=1,
        name=role_name,
    )
    user_id = uuid4()
    new_user = User(
        id=user_id,
        username=username,
        email=email,
        active=True,
        role_id=role.id,
    )

    role_repository.get_by_name.return_value = role
    user_repository.insert.return_value = new_user
    hasher.hash.side_effect = lambda pwd: f"hashed_{pwd}"
    created_user = await user_service.create_user(
        username=username,
        password=SecretStr(password),
        email=email,
        **role_kwargs,
    )

    role_repository.get_by_name.assert_awaited_once_with(role_name)
    hasher.hash.assert_awaited_once_with(password)
    user_repository.insert.assert_awaited_once_with(
        username=username,
        hashed_password=f"hashed_{password}",
        email=email,
        role_id=role.id,
    )
    assert created_user is new_user

    assert created_user == new_user


async def test_create_user_raises_if_role_not_exists(
    user_service: UserService,
    role_repository,
):
    role_repository.get_by_name.return_value = None

    with pytest.raises(RoleNotFound):
        await user_service.create_user(
            username="newuser",
            password=SecretStr("newpassword"),
            email="test@test.com",
        )


async def test_create_user_raises_if_email_already_exists(
    user_service: UserService,
    user_repository,
    role_repository,
):
    role = Role(
        id=1,
        name=Roles.USER.value,
    )

    role_repository.get_by_name.return_value = role
    user_repository.insert.return_value = None

    with pytest.raises(UserAlreadyExists):
        await user_service.create_user(
            username="newuser",
            password=SecretStr("newpassword"),
            email="test@test.com",
        )


################################# TEST GET USER #################################
async def test_get_user(
    user_service: UserService,
    user_repository,
):
    user_id = uuid4()
    user = User(
        id=user_id,
        email="test@test.com",
        username="test",
        active=True,
    )

    user_repository.get_by_id.return_value = user

    result = await user_service.get_user(user_id)

    assert result is user

    user_repository.get_by_id.assert_awaited_once_with(
        user_id=user_id,
    )


async def test_get_user_not_found(
    user_service: UserService,
    user_repository,
):
    user_repository.get_by_id.return_value = None

    with pytest.raises(UserNotFound):
        await user_service.get_user(uuid4())


################################# TEST GET USER BY EMAIL #################################
async def test_get_user_by_email(
    user_service: UserService,
    user_repository,
):
    user = User(
        id=uuid4(),
        email="test@test.com",
        username="test",
        active=True,
    )

    user_repository.get_by_email.return_value = user

    result = await user_service.get_user_by_email(email=user.email)

    assert result is user

    user_repository.get_by_email.assert_awaited_once_with(
        email=user.email,
    )


async def test_get_user_by_email_not_found(
    user_service: UserService,
    user_repository,
):
    user_repository.get_by_email.return_value = None
    with pytest.raises(UserNotFound):
        await user_service.get_user_by_email(email="nonexistent@test.com")


################################# TEST ASSIGN ROLE #################################
async def test_assign_role_success(
    user_service: UserService,
    user_repository,
    role_repository,
):
    user_id = uuid4()

    role = Role(
        id=1,
        name="admin",
    )

    updated_user = User(
        id=user_id,
        email="test@test.com",
        username="test",
        active=True,
        role_id=role.id,
    )

    role_repository.get_by_name.return_value = role
    user_repository.update_role.return_value = updated_user

    await user_service.assign_role(
        user_id=user_id,
        role_name=Roles.ADMIN,
    )

    role_repository.get_by_name.assert_awaited_once_with(
        name=Roles.ADMIN.value,
    )

    user_repository.update_role.assert_awaited_once_with(
        user_id=user_id,
        role_id=role.id,
    )


async def test_assign_role_raises_if_role_not_exists(
    user_service: UserService,
    user_repository,
    role_repository,
):
    role_repository.get_by_name.return_value = None

    with pytest.raises(RoleNotFound):
        await user_service.assign_role(
            user_id=uuid4(),
            role_name=Roles.ADMIN,
        )

    role_repository.get_by_name.assert_awaited_once()
    user_repository.update_role.assert_not_called()


async def test_assign_role_raises_if_update_failed(
    user_service,
    role_repository,
    user_repository,
):
    role = Role(id=uuid4(), name="admin")
    role_repository.get_by_name.return_value = role
    user_repository.update_role.return_value = False

    with pytest.raises(UserNotFound):
        await user_service.assign_role(uuid4(), Roles.ADMIN)


################################# TEST SET ACTIVE #################################
async def test_set_active_delegates_to_repository(
    user_service: UserService,
    user_repository,
):
    user_id = uuid4()
    updated_user = User(
        id=user_id,
        email="test@test.com",
        username="test",
        active=False,
    )

    user_repository.update_active.return_value = updated_user

    await user_service.set_active(
        user_id=user_id,
        active=False,
    )

    user_repository.update_active.assert_awaited_once_with(
        user_id=user_id,
        active=False,
    )


async def test_set_active_raises_if_update_failed(
    user_service: UserService,
    user_repository,
):
    user_repository.update_active.return_value = None

    with pytest.raises(UserNotFound):
        await user_service.set_active(
            user_id=uuid4(),
            active=True,
        )


################################# TEST UPDATE LAST LOGIN #################################
async def test_update_last_login_success(
    user_service: UserService,
    user_repository,
):
    user_repository.update_last_login.return_value = True

    await user_service.update_last_login_now(user_id=uuid4())

    user_repository.update_last_login.assert_awaited_once()


async def test_update_last_login_raises_if_update_failed(
    user_service: UserService,
    user_repository,
):
    user_repository.update_last_login.return_value = False
    with pytest.raises(UserNotFound):
        await user_service.update_last_login_now(
            user_id=uuid4(),
        )


################################# TEST UPDATE MFA STATE #################################
async def test_update_mfa_state_success(
    user_service: UserService,
    user_repository,
):
    user_repository.update_mfa_state.return_value = True

    await user_service.update_mfa_state(user_id=uuid4(), mfa_enabled=True)

    user_repository.update_mfa_state.assert_awaited_once()


async def test_update_mfa_state_raises_if_update_failed(
    user_service: UserService,
    user_repository,
):
    user_repository.update_mfa_state.return_value = False
    with pytest.raises(UserNotFound):
        await user_service.update_mfa_state(
            user_id=uuid4(),
            mfa_enabled=True,
        )


################################# TEST SET PASSWORD #################################
async def test_update_password_success(
    user_service: UserService,
    user_repository,
):
    user_repository.update_password.return_value = True

    await user_service.set_password(user_id=uuid4(), new_password=SecretStr("new_password"))

    user_repository.update_password.assert_awaited_once()


async def test_update_password_raises_if_update_failed(
    user_service: UserService,
    user_repository,
):
    user_repository.update_password.return_value = False
    with pytest.raises(UserNotFound):
        await user_service.set_password(
            user_id=uuid4(),
            new_password=SecretStr("new_password"),
        )


################################# TEST CHANGE PASSWORD #################################
async def test_change_password_success(
    user_service: UserService,
    user_repository,
    hasher,
):
    user_id = uuid4()
    user_repository.get_by_id.return_value = User(
        id=user_id,
        email="test@test.com",
        username="test",
        active=True,
        hashed_password="old-hash",
    )
    hasher.verify.return_value = True

    await user_service.change_password(
        user_id=user_id,
        old_password=SecretStr("old_password"),
        new_password=SecretStr("new_password"),
    )

    user_repository.update_password.return_value = True


async def test_change_password_raises_if_invalid_current_password(
    user_service: UserService,
    user_repository,
    hasher,
):
    user_id = uuid4()
    user_repository.get_by_id.return_value = User(
        id=user_id,
        email="test@test.com",
        username="test",
        active=True,
        hashed_password="old-hash",
    )
    hasher.verify.return_value = False

    with pytest.raises(InvalidCurrentPassword):
        await user_service.change_password(
            user_id=user_id,
            old_password=SecretStr("old_password"),
            new_password=SecretStr("new_password"),
        )
    user_repository.update_password.return_value = False
