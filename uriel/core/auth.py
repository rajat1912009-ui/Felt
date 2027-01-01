

from __future__ import annotations

import ctypes
import ctypes.util
import getpass
import os
import pwd
import sys

from ctypes import POINTER, Structure, byref, c_char_p, c_int, c_void_p


PAM_SERVICE = "login"

PAM_SUCCESS = 0
PAM_PROMPT_ECHO_OFF = 1
PAM_PROMPT_ECHO_ON = 2
PAM_ERROR_MSG = 3
PAM_TEXT_INFO = 4

PAM_CONV_ERR = 19
PAM_BUF_ERR = 5

PAM_AUTHENTICATE_FLAGS = 0
PAM_ACCOUNT_FLAGS = 0


class AuthenticationError(RuntimeError):
    """PAM authentication or account validation failed."""


class PamMessage(Structure):
    """One message supplied by the PAM conversation."""

    _fields_ = (
        ("msg_style", c_int),
        ("msg", c_char_p),
    )


class PamResponse(Structure):
    """One response returned to the PAM conversation."""

    _fields_ = (
        ("resp", c_void_p),
        ("resp_retcode", c_int),
    )


class PamConversation(Structure):
    """PAM conversation callback and application context."""

    pass


ConversationCallback = ctypes.CFUNCTYPE(
    c_int,
    c_int,
    POINTER(POINTER(PamMessage)),
    POINTER(POINTER(PamResponse)),
    c_void_p,
)

PamConversation._fields_ = (
    ("conv", ConversationCallback),
    ("appdata_ptr", c_void_p),
)


def _load_pam() -> tuple[ctypes.CDLL, ctypes.CDLL]:
    """
    Load PAM and the process C allocator.

    Input:
        None.

    Output:
        Loaded PAM and C runtime libraries.

    Failures:
        Raises AuthenticationError when either library is unavailable.

    Side effects:
        Loads shared libraries into the current process.
    """
    library_path = ctypes.util.find_library("pam")

    if library_path is None:
        raise AuthenticationError(
            "PAM library was not found. Master operations are unavailable."
        )

    try:
        pam_library = ctypes.CDLL(library_path)
        c_library = ctypes.CDLL(None)
    except OSError as exc:
        raise AuthenticationError(
            f"Could not load PAM libraries: {exc}"
        ) from exc

    pam_library.pam_start.argtypes = (
        c_char_p,
        c_char_p,
        POINTER(PamConversation),
        POINTER(c_void_p),
    )
    pam_library.pam_start.restype = c_int

    pam_library.pam_authenticate.argtypes = (c_void_p, c_int)
    pam_library.pam_authenticate.restype = c_int

    pam_library.pam_acct_mgmt.argtypes = (c_void_p, c_int)
    pam_library.pam_acct_mgmt.restype = c_int

    pam_library.pam_end.argtypes = (c_void_p, c_int)
    pam_library.pam_end.restype = c_int

    pam_library.pam_strerror.argtypes = (c_void_p, c_int)
    pam_library.pam_strerror.restype = c_char_p

    c_library.calloc.argtypes = (ctypes.c_size_t, ctypes.c_size_t)
    c_library.calloc.restype = c_void_p

    c_library.malloc.argtypes = (ctypes.c_size_t,)
    c_library.malloc.restype = c_void_p

    c_library.free.argtypes = (c_void_p,)
    c_library.free.restype = None

    return pam_library, c_library


def _current_username() -> str:
    """
    Resolve the account associated with the current effective UID.

    Input:
        None.

    Output:
        Local system username.

    Failures:
        Raises AuthenticationError when the UID has no passwd entry.

    Side effects:
        Reads the system passwd database.
    """
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError as exc:
        raise AuthenticationError(
            f"No system account exists for UID {os.getuid()}."
        ) from exc


def _make_conversation(
    c_library: ctypes.CDLL,
) -> tuple[ConversationCallback, list[str]]:
    """
    Build the PAM conversation callback.

    Input:
        c_library: Loaded C runtime library used for PAM-owned allocations.

    Output:
        Callback and a mutable list containing callback failures.

    Failures:
        Unsupported PAM prompts and input failures return PAM_CONV_ERR.

    Side effects:
        Reads secret input through getpass and writes PAM messages to stderr.
    """
    failures: list[str] = []

    def converse(
        message_count: int,
        messages: POINTER(POINTER(PamMessage)),
        response_pointer: POINTER(POINTER(PamResponse)),
        application_context: c_void_p,
    ) -> int:
        del application_context

        if message_count <= 0 or not messages:
            failures.append("PAM supplied an invalid conversation.")
            return PAM_CONV_ERR

        response_memory = c_library.calloc(
            message_count,
            ctypes.sizeof(PamResponse),
        )

        if not response_memory:
            failures.append("Could not allocate PAM response memory.")
            return PAM_BUF_ERR

        responses = ctypes.cast(
            response_memory,
            POINTER(PamResponse),
        )

        allocated_secrets: list[int] = []

        try:
            for index in range(message_count):
                message = messages[index].contents
                message_text = (
                    message.msg.decode("utf-8", errors="replace")
                    if message.msg
                    else ""
                )

                if message.msg_style == PAM_TEXT_INFO:
                    print(message_text, file=sys.stderr)
                    continue

                if message.msg_style == PAM_ERROR_MSG:
                    print(message_text, file=sys.stderr)
                    continue

                if message.msg_style == PAM_PROMPT_ECHO_ON:
                    failures.append(
                        "PAM requested an unsupported visible response."
                    )
                    raise ValueError(failures[-1])

                if message.msg_style != PAM_PROMPT_ECHO_OFF:
                    failures.append(
                        f"PAM supplied an unsupported message style: "
                        f"{message.msg_style}."
                    )
                    raise ValueError(failures[-1])

                secret = getpass.getpass(message_text or "Password: ")
                encoded_secret = bytearray(secret.encode("utf-8"))

                secret_memory = c_library.malloc(
                    len(encoded_secret) + 1
                )

                if not secret_memory:
                    encoded_secret[:] = b"\0" * len(encoded_secret)
                    failures.append(
                        "Could not allocate PAM secret memory."
                    )
                    raise MemoryError(failures[-1])

                ctypes.memmove(
                    secret_memory,
                    bytes(encoded_secret) + b"\0",
                    len(encoded_secret) + 1,
                )

                encoded_secret[:] = b"\0" * len(encoded_secret)

                responses[index].resp = secret_memory
                responses[index].resp_retcode = 0
                allocated_secrets.append(secret_memory)

            response_pointer[0] = responses
            return PAM_SUCCESS

        except (EOFError, KeyboardInterrupt):
            failures.append("Password entry was cancelled.")
        except Exception as exc:
            if not failures:
                failures.append(f"PAM conversation failed: {exc}")

        for secret_memory in allocated_secrets:
            c_library.free(secret_memory)

        c_library.free(response_memory)
        return PAM_CONV_ERR

    callback = ConversationCallback(converse)
    return callback, failures


def authenticate_current_user() -> None:
    """
    Authenticate the current system user through the login PAM service.

    Input:
        None. The username is resolved from the current UID.

    Output:
        None when authentication and account checks succeed.

    Failures:
        Raises AuthenticationError for rejected credentials, expired
        accounts, unavailable PAM, or conversation failures.

    Side effects:
        Prompts for the account password without echoing it.
        Contacts the system PAM stack. Does not elevate privileges,
        cache credentials, or store passwords.
    """
    pam_library, c_library = _load_pam()
    username = _current_username()

    callback, conversation_failures = _make_conversation(c_library)

    conversation = PamConversation(
        conv=callback,
        appdata_ptr=None,
    )

    pam_handle = c_void_p()
    final_status = PAM_SUCCESS

    try:
        final_status = pam_library.pam_start(
            PAM_SERVICE.encode("utf-8"),
            username.encode("utf-8"),
            byref(conversation),
            byref(pam_handle),
        )

        if final_status != PAM_SUCCESS:
            raise AuthenticationError(
                f"Could not start PAM authentication: "
                f"{_pam_error(pam_library, pam_handle, final_status)}"
            )

        final_status = pam_library.pam_authenticate(
            pam_handle,
            PAM_AUTHENTICATE_FLAGS,
        )

        if final_status != PAM_SUCCESS:
            if conversation_failures:
                raise AuthenticationError(conversation_failures[-1])

            raise AuthenticationError(
                f"Authentication failed: "
                f"{_pam_error(pam_library, pam_handle, final_status)}"
            )

        final_status = pam_library.pam_acct_mgmt(
            pam_handle,
            PAM_ACCOUNT_FLAGS,
        )

        if final_status != PAM_SUCCESS:
            raise AuthenticationError(
                f"Account validation failed: "
                f"{_pam_error(pam_library, pam_handle, final_status)}"
            )

    except KeyboardInterrupt as exc:
        raise AuthenticationError(
            "Authentication was interrupted."
        ) from exc

    finally:
        if pam_handle:
            pam_library.pam_end(pam_handle, final_status)


def _pam_error(
    pam_library: ctypes.CDLL,
    pam_handle: c_void_p,
    status: int,
) -> str:
    """
    Translate a PAM status code into a readable message.

    Input:
        pam_library: Loaded PAM library.
        pam_handle: PAM handle, possibly null.
        status: PAM return code.

    Output:
        Human-readable PAM error message.

    Failures:
        Returns a fallback message if PAM supplies no description.

    Side effects:
        None.
    """
    message = pam_library.pam_strerror(pam_handle, status)

    if not message:
        return f"PAM error {status}"

    return message.decode("utf-8", errors="replace")
