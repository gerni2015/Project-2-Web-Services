from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, field_validator

from .resorts import CITIES, RESORT_IDS

Role = Literal["user", "admin"]
Liquid = Literal["diesel", "gas95", "gas98"]
Fuel = Literal["diesel", "gas95", "gas98", "electric"]  # electric: coche electrico, para en un cargador
City = StrEnum("City", {k: k for k in CITIES})
# Se quitan mayusculas para que "Ana@x.com" y "ana@x.com" sean la misma cuenta.
Email = Annotated[EmailStr, AfterValidator(str.lower)]
Password = Annotated[str, Field(min_length=8, max_length=128)]
Name = Annotated[str, Field(min_length=1, max_length=80)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RegisterIn(Body):
    email: Email = Field(examples=["ana@example.com"])
    password: Password = Field(examples=["una-clave-larga"])
    name: Name = Field(examples=["Ana"])
    role: Role = Field("user", description="Solo un admin puede crear otro admin.")


class LoginIn(Body):
    email: Email = Field(examples=["ana@example.com"])
    password: str = Field(max_length=128, examples=["una-clave-larga"])


class RefreshIn(Body):
    refresh_token: str = Field(max_length=2000, examples=["eyJhbGciOiJIUzI1NiJ9.eyJ0eXBlIjoicmVmcmVzaCJ9.firma"])


class TokensOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"]
    expires_in: int = Field(description="Segundos hasta que caduca el access token.", examples=[900])
    role: Role
    user_id: str


class Car(Body):
    """Ciudad de salida y tipo de coche, para no escribirlos cada vez."""
    city: City = City.lleida
    fuel: Fuel = "diesel"


class Place(Body):
    lat: float = Field(ge=-90, le=90, examples=[41.62])
    lon: float = Field(ge=-180, le=180, examples=[0.62])


class RouteIn(Body):
    """Di `city` o `position`. La posición no se guarda en ningún sitio."""
    resort_id: str = Field(max_length=60, examples=["cerler"])
    city: City | None = Field(None, examples=["lleida"])
    position: Place | None = Field(None, examples=[None])
    fuel: Fuel = Field("diesel", description="`electric` busca cargadores en vez de gasolineras.")


class LineIn(Body):
    """El camino pasando por una gasolinera o un cargador. Di `city` o `position`."""
    resort_id: str = Field(max_length=60, examples=["cerler"])
    city: City | None = Field(None, examples=["lleida"])
    position: Place | None = Field(None, examples=[None])
    via: Place


class UserUpdate(Body):
    """Solo se cambia lo que se envia."""
    name: Name | None = None
    email: Email | None = None
    password: Password | None = None
    current_password: str | None = Field(None, max_length=128, description="Obligatoria para cambiar tu propia clave o email.")
    favorites: list[str] | None = Field(None, max_length=20, examples=[["formigal-panticosa", "cerler"]])

    car: Car | None = None

    @field_validator("favorites")
    @classmethod
    def known_resorts(cls, value):
        if value is None:
            return None
        if unknown := set(value) - RESORT_IDS:
            raise ValueError(f"Estaciones desconocidas: {', '.join(sorted(unknown))}")
        return list(dict.fromkeys(value))


class RoleIn(Body):
    role: Role = Field(examples=["admin"])


def pick_car(car: dict | None) -> dict | None:
    return {k: car[k] for k in Car.model_fields if k in car} if car else None


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    role: Role
    favorites: list[str]
    car: Car | None = None
    created_at: datetime

    @classmethod
    def of(cls, doc: dict) -> "UserOut":
        return cls(id=str(doc["_id"]), **{k: doc[k] for k in ("email", "name", "role", "favorites", "created_at")},
                   # Las cuentas antiguas guardaban tambien consumo, deposito y personas: se ignoran.
                   car=pick_car(doc.get("car")))


# Ejemplos para OpenAPI
USER_EXAMPLE = {"id": "6b2990f876895d6b1e5da66a", "email": "ana@example.com", "name": "Ana", "role": "user",
                "favorites": ["cerler"], "car": {"city": "lleida", "fuel": "diesel"}, "created_at": "2026-12-20T18:00:00Z"}
TOKENS_EXAMPLE = {"access_token": "eyJhbGciOiJIUzI1NiJ9.eyJ0eXBlIjoiYWNjZXNzIn0.firma",
                  "refresh_token": "eyJhbGciOiJIUzI1NiJ9.eyJ0eXBlIjoicmVmcmVzaCJ9.firma", "token_type": "bearer",
                  "expires_in": 900, "role": "user", "user_id": "6b2990f876895d6b1e5da66a"}


class UserPage(BaseModel):
    items: list[UserOut]
    page: int
    limit: int
    total: int
