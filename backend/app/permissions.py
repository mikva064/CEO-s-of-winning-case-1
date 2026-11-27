"""Кто какие данные вносит.

Читать паспорт и картину по стаду могут все вошедшие сотрудники: паспорт —
общий источник правды. Вносит и правит данные только та служба, которая
за них отвечает. Руководитель видит всё, включая журнал изменений, но не правит.
Администратор может всё (заводит пользователей, исправляет ошибки переноса).
"""

from app.models import Role

Z = Role.zootechnician
V = Role.veterinarian
O = Role.operator  # noqa: E741
M = Role.manager

WRITE_ROLES: dict[str, set[Role]] = {
    "animals": {Z},
    "groups": {Z},
    "bulls": {Z},
    "inseminations": {Z},
    "movements": {Z},
    "disposals": {Z, V},
    "calvings": {O, Z},
    "milk_tests": {O},
    "treatments": {V},
    "vet_events": {V},
}

AUDIT_READ_ROLES: set[Role] = {M}
