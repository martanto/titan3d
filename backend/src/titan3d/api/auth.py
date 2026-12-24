"""Who may use the server: clients with a token, or people with the password."""

import base64
import secrets

from loguru import logger
from fastapi import Request
from sqlalchemy.exc import SQLAlchemyError
from starlette.types import ASGIApp
from fastapi.responses import Response, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from titan3d.api import API_PREFIX
from titan3d.config import Settings


OPEN_PATHS = {f"{API_PREFIX}/health", f"{API_PREFIX}/health/ready"}


def bearer_token(request: Request) -> str | None:
    """Token in the ``Authorization`` header."""
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    return value.strip() or None if scheme.lower() == "bearer" else None


class AuthMiddleware(BaseHTTPMiddleware):
    """Refuse every request without a valid token or password, except health checks."""

    def __init__(self, app: ASGIApp, settings: Settings):
        super().__init__(app)
        self.user = (settings.basic_auth_user or "").encode()
        self.password = (settings.basic_auth_password or "").encode()
        self.basic = settings.basic_auth_enabled

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        """Check the credentials."""
        if request.url.path in OPEN_PATHS or request.method == "OPTIONS":
            return await call_next(request)
        if token := bearer_token(request):
            try:
                valid = await run_in_threadpool(
                    request.app.state.tokens.authenticate, token
                )
            except SQLAlchemyError:
                logger.exception("cannot check a token")
                return JSONResponse(
                    {"detail": "The database is not available."}, status_code=503
                )
            if valid:
                return await call_next(request)
            detail = "The token is wrong, expired or revoked."
        elif self.basic and self._password_matches(request):
            return await call_next(request)
        else:
            detail = "Authentication required."
        response = JSONResponse({"detail": detail}, status_code=401)
        response.headers.append("WWW-Authenticate", 'Bearer realm="titan3d"')
        if self.basic:  # makes browsers ask for the password
            response.headers.append("WWW-Authenticate", 'Basic realm="titan3d"')
        return response

    def _password_matches(self, request: Request) -> bool:
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("basic "):
            return False
        try:
            user, _, password = base64.b64decode(header[6:]).partition(b":")
        except ValueError:
            return False
        return secrets.compare_digest(user, self.user) and secrets.compare_digest(
            password, self.password
        )
