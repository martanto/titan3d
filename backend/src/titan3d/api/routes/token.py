"""The caller's own access token: when it ends, and renewing it."""

from fastapi import Response, APIRouter

from titan3d.api.deps import TokensDep, CurrentTokenDep
from titan3d.db.tokens import TokenError
from titan3d.api.errors import Conflict
from titan3d.api.schemas.token import TokenOut, NewTokenOut


router = APIRouter(
    prefix="/token",
    tags=["token"],
    responses={401: {"description": "No valid token in the request"}},
)


@router.get("", summary="Expiry of your token")
def get_token(token: CurrentTokenDep) -> TokenOut:
    """Name and dates of the token that this request was sent with."""
    return TokenOut(
        name=token.name, created_at=token.created_at, expires_at=token.expires_at
    )


@router.post(
    "/refresh",
    summary="Renew your token",
    responses={409: {"description": "This token was already replaced"}},
)
def refresh_token(
    token: CurrentTokenDep, tokens: TokensDep, response: Response
) -> NewTokenOut:
    """A new token with the same lifetime. The old one works until the new one is first
    used, and 24 hours longer. If the answer is lost, ask again with the old token."""
    try:
        secret, new = tokens.renew(token)
    except TokenError as exc:
        raise Conflict(str(exc)) from exc
    response.headers["Cache-Control"] = "no-store"
    return NewTokenOut(
        name=new.name,
        created_at=new.created_at,
        expires_at=new.expires_at,
        token=secret,
    )
