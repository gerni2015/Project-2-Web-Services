from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..errors import errors
from ..logs import event
from ..security import OptionalUser, visitor

router = APIRouter(tags=["usage"])


class PageView(BaseModel):
    page: Literal["hoy", "mapa", "ruta", "planificar", "carburantes", "comparar", "estacion", "perfil", "entrar",
                  "admin", "otra"] = Field(examples=["estacion"])
    detail: Annotated[str | None, Field(pattern=r"^[a-z0-9-]{1,40}$", description="La estación o la pestaña", examples=["cerler"])] = None
    visit: Annotated[str, Field(pattern=r"^[a-z0-9]{8,32}$", description="Al azar; dura lo que la pestaña abierta",
                                examples=["k3x9a1b7q2"])]


@router.post("/views", status_code=204, dependencies=[Depends(visitor)], responses=errors(400, 401, 429))
async def page_view(body: PageView, user: OptionalUser):
    """La web avisa de cada página que se abre. Solo se apunta en los logs (Loki), que se borran a los 7 días:
    en Grafana se ve quién entra y en qué páginas. Sin cuenta, solo queda `visit`, que no identifica a nadie."""
    event("page_view", page=body.page, detail=body.detail, visit=body.visit,
          user=user and user["email"], role=user and user["role"])
