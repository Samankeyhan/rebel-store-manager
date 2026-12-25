from pydantic import BaseModel, ConfigDict, Field

# Longer than any password the rules accept (db/passwords.py), short enough that hashing one costs nothing extra.
MAX_TYPED = 256

ROLE = "MANAGER (everything) or VIEWER (reads everything, changes nothing); db/users.py ROLES"


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(max_length=MAX_TYPED)
    password: str = Field(max_length=MAX_TYPED)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(max_length=MAX_TYPED)
    new_password: str = Field(max_length=MAX_TYPED)


class AccountUpdate(BaseModel):
    """What a user changes about themselves."""

    model_config = ConfigDict(extra="forbid")

    mobile: str | None = Field(max_length=40, description="An Iranian mobile number; null or blank clears it")


class UserOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    username: str
    display_name: str
    role: str = Field(description=ROLE)
    mobile: str | None
    is_active: int
    must_change_password: int
    last_seen_at: str | None = Field(description="UTC; exact to about five minutes")
    created_at: str


class MeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: UserOut
    permissions: list[str] = Field(description="What the role may do: read, write, manage_users")
    csrf_token: str = Field(description="Every write sends it back in the X-CSRF-Token header")


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(max_length=MAX_TYPED)
    display_name: str = Field(max_length=MAX_TYPED)
    role: str = Field(description=ROLE)
    mobile: str | None = Field(default=None, max_length=40)


class UserUpdate(BaseModel):
    """Only the fields sent change. The username never changes."""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, max_length=MAX_TYPED)
    role: str | None = Field(default=None, description=ROLE)
    mobile: str | None = Field(default=None, max_length=40)
    is_active: int | None = Field(default=None, ge=0, le=1)


class OneTimePasswordOut(BaseModel):
    """Shown once: it is stored only as a hash."""

    model_config = ConfigDict(extra="forbid")

    user: UserOut
    one_time_password: str
    valid_days: int
