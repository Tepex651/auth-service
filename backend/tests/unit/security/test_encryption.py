import base64

import pytest
from cryptography.fernet import Fernet, InvalidToken

from app.security.password.encryption import Encryption


def test_encrypt_decrypt_round_trip():
    current_key = Fernet.generate_key().decode()
    encryption = Encryption(current_key=current_key)

    plaintext = "This is a secret message."
    ciphertext = encryption.encrypt(plaintext)
    decrypted = encryption.decrypt(ciphertext)

    assert decrypted == plaintext


def test_decrypt_with_previous_key():
    first_key = Fernet.generate_key().decode()
    encryption = Encryption(current_key=first_key)

    plaintext = "This is a secret message."
    ciphertext = encryption.fernet.encrypt(plaintext.encode()).decode()

    # generate new key
    new_key = Fernet.generate_key().decode()
    # set first key as previous key
    new_encryption = Encryption(current_key=new_key, previous_key=first_key)
    decrypted = new_encryption.decrypt(ciphertext)

    assert decrypted == plaintext


def test_rotate_changes_ciphertext_and_still_decryptable():
    plaintext = "This is a secret message."
    first_key = Fernet.generate_key().decode()
    encryption = Encryption(current_key=first_key)

    encrypted_data = encryption.encrypt(plaintext)

    # generate new key
    new_key = Fernet.generate_key().decode()
    # set first_key as previous key
    new_encryption = Encryption(current_key=new_key, previous_key=first_key)

    new_encrypted_data = new_encryption.rotate(encrypted_data)
    assert new_encrypted_data != encrypted_data

    decrypted_data = new_encryption.decrypt(new_encrypted_data)
    assert decrypted_data == plaintext

    # Rotation must allow removing the previous key, not just decrypting with both.
    assert Encryption(current_key=new_key).decrypt(new_encrypted_data) == plaintext
    with pytest.raises(InvalidToken):
        encryption.decrypt(new_encrypted_data)


def test_decrypt_with_wrong_key_raises_InvalidToken():
    current_key = Fernet.generate_key().decode()
    encryption = Encryption(current_key=current_key)

    encrypted_data = encryption.encrypt("This is a secret message.")

    # create new encryption with different key
    wrong_key = Fernet.generate_key().decode()
    wrong_encryption = Encryption(current_key=wrong_key)

    with pytest.raises(InvalidToken):
        wrong_encryption.decrypt(encrypted_data)


def test_init_without_previous_key_works():
    current_key = Fernet.generate_key().decode()
    encryption = Encryption(current_key=current_key)

    plaintext = "This is a secret message."
    ciphertext = encryption.encrypt(plaintext)
    decrypted = encryption.decrypt(ciphertext)

    assert decrypted == plaintext

    rotated = encryption.rotate(ciphertext)
    assert rotated != ciphertext
    decrypted_rotated = encryption.decrypt(rotated)
    assert decrypted_rotated == plaintext


@pytest.mark.parametrize("plaintext", ["", "секрет 🔑", "first\nsecond\x00third"])
def test_encrypt_decrypt_preserves_text(plaintext):
    encryption = Encryption(current_key=Fernet.generate_key().decode())

    assert encryption.decrypt(encryption.encrypt(plaintext)) == plaintext


def test_encrypt_uses_current_key_when_previous_key_is_configured():
    current_key = Fernet.generate_key().decode()
    previous_key = Fernet.generate_key().decode()
    encryption = Encryption(current_key=current_key, previous_key=previous_key)

    ciphertext = encryption.encrypt("secret")

    assert Encryption(current_key=current_key).decrypt(ciphertext) == "secret"
    with pytest.raises(InvalidToken):
        Encryption(current_key=previous_key).decrypt(ciphertext)


def test_encrypt_same_text_produces_different_ciphertexts():
    encryption = Encryption(current_key=Fernet.generate_key().decode())

    first = encryption.encrypt("secret")
    second = encryption.encrypt("secret")

    assert first != second
    assert encryption.decrypt(first) == encryption.decrypt(second) == "secret"


@pytest.mark.parametrize("operation", ["decrypt", "rotate"])
@pytest.mark.parametrize("ciphertext", ["", "not-a-fernet-token"])
def test_rejects_malformed_ciphertext(operation, ciphertext):
    encryption = Encryption(current_key=Fernet.generate_key().decode())

    with pytest.raises(InvalidToken):
        getattr(encryption, operation)(ciphertext)


@pytest.mark.parametrize("operation", ["decrypt", "rotate"])
def test_rejects_tampered_ciphertext(operation):
    encryption = Encryption(current_key=Fernet.generate_key().decode())
    ciphertext = encryption.encrypt("secret")
    raw = bytearray(base64.urlsafe_b64decode(ciphertext))
    raw[-1] ^= 1
    tampered = base64.urlsafe_b64encode(raw).decode()

    with pytest.raises(InvalidToken):
        getattr(encryption, operation)(tampered)


def test_rotation_rejects_ciphertext_from_unknown_key():
    unknown = Encryption(current_key=Fernet.generate_key().decode())
    encryption = Encryption(
        current_key=Fernet.generate_key().decode(),
        previous_key=Fernet.generate_key().decode(),
    )

    with pytest.raises(InvalidToken):
        encryption.rotate(unknown.encrypt("secret"))
