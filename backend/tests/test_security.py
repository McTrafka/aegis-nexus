from aegis_nexus.security import (
    hash_password,
    hash_token,
    new_csrf_token,
    new_session_token,
    verify_password,
)


def test_argon2id_password_hash() -> None:
    encoded = hash_password("Correct-Horse-Battery-2026")
    assert encoded.startswith("$argon2id$")
    assert verify_password(encoded, "Correct-Horse-Battery-2026")
    assert not verify_password(encoded, "wrong-password")


def test_raw_tokens_are_not_database_values() -> None:
    session_token = new_session_token()
    csrf_token = new_csrf_token()
    assert len(session_token) >= 64
    assert len(csrf_token) >= 40
    assert session_token not in hash_token(session_token)
    assert csrf_token not in hash_token(csrf_token)
    assert len(hash_token(session_token)) == 64
