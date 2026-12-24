"""Access token response models."""

from pydantic import Field, BaseModel


class TokenOut(BaseModel):
    """An access token without its secret."""

    name: str
    created_at: str
    expires_at: str = Field(description="The token works until this time, UTC")


class NewTokenOut(TokenOut):
    """A new access token; its secret is shown only here."""

    token: str
