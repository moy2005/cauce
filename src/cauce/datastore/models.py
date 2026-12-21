"""Django busca los modelos aquí; viven en `infrastructure`."""

from cauce.datastore.infrastructure.models import DataRow, DataTable

__all__ = ["DataRow", "DataTable"]
