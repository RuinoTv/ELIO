"""Safe application information after current Owner-account authorization."""

from dataclasses import dataclass
import psycopg

from database.connection import get_connection
from services.permissions import AuthorizationError, Permission, has_permission, require_permission


class SettingsUnavailableError(Exception):
    """Account authorization could not be checked."""


@dataclass(frozen=True, slots=True)
class OwnerSettingsInfo:
    username: str
    role_key: str = "settings_owner"
    language_key: str = "settings_current_language"
    theme: str = "Emerald Luxury"
    application_name: str = "ELIO"
    description_key: str = "settings_description"


class OwnerSettingsService:
    def __init__(self, connection_factory=get_connection):
        self._connect = connection_factory

    def load(self, *, actor) -> OwnerSettingsInfo:
        if not has_permission(actor, Permission.ACCESS_OWNER_SETTINGS) or actor.user_role != "owner":
            raise AuthorizationError("Owner settings access denied")
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                require_permission(actor, Permission.ACCESS_OWNER_SETTINGS, cursor=cursor)
            return OwnerSettingsInfo(username=actor.username)
        except psycopg.Error:
            raise SettingsUnavailableError("settings_unavailable") from None
