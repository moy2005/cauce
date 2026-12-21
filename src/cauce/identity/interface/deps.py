"""Raíz de composición: une los casos de uso con sus implementaciones."""

from cauce.identity.infrastructure.gateways import DjangoAccounts, DjangoSecondFactors

accounts = DjangoAccounts()
second_factors = DjangoSecondFactors()
