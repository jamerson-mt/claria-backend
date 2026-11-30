"""Módulo Access — domínio operacional escolar (pareamento, turmas, alunos e chamadas)."""

from app.modules.access.router import router
from app.modules.access.service import AccessService, seed_default_data

__all__ = ["AccessService", "router", "seed_default_data"]
