"""Typed domain exception hierarchy."""


class DomainError(Exception):
    """Base domain exception."""

    code: str = "DOMAIN_ERROR"
    http_status: int = 400

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class EntityNotFoundError(DomainError):
    code = "ENTITY_NOT_FOUND"
    http_status = 404


class ValidationError(DomainError):
    code = "VALIDATION_ERROR"
    http_status = 422


class PolicyValidationError(ValidationError):
    code = "POLICY_VALIDATION_ERROR"


class MarketDataValidationError(ValidationError):
    code = "MARKET_DATA_VALIDATION_ERROR"


class ClientIsolationError(DomainError):
    code = "CLIENT_ISOLATION_VIOLATION"
    http_status = 403


class InvalidStateTransitionError(DomainError):
    code = "INVALID_STATE_TRANSITION"
    http_status = 409


class ComplianceRejectionError(DomainError):
    code = "COMPLIANCE_REJECTED"
    http_status = 422


class StaleAuthorizationError(DomainError):
    code = "STALE_AUTHORIZATION"
    http_status = 409


class OptimisticLockError(DomainError):
    code = "OPTIMISTIC_LOCK_CONFLICT"
    http_status = 409


class DuplicateOrderError(DomainError):
    code = "DUPLICATE_ORDER"
    http_status = 409


class InsufficientFundsError(DomainError):
    code = "INSUFFICIENT_FUNDS"
    http_status = 422


class InsufficientHoldingsError(DomainError):
    code = "INSUFFICIENT_HOLDINGS"
    http_status = 422


class OptimizationFailedError(DomainError):
    code = "OPTIMIZATION_FAILED"
    http_status = 422
