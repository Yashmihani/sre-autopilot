"""Idempotent seeding of RBAC data, monitored services and the initial admin account."""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.audit import write_audit
from app.core.permissions import PERMISSIONS, ROLE_DESCRIPTIONS, ROLE_PERMISSIONS
from app.core.security import hash_password_async
from app.database.models import Permission, Role, Service, User
from app.database.models.enums import ActorType
from app.database.session import SessionLocal

logger = logging.getLogger(__name__)

SERVICES = [
    ("order-service", "api", "Accepts and tracks customer orders", "sre-order-service"),
    ("inventory-service", "api", "Stock levels and inventory synchronisation", "sre-inventory-service"),
    ("warehouse-service", "api", "Warehouse receiving and put-away", "sre-warehouse-service"),
    ("database-service", "database", "Shared logistics database tier", "sre-database-service"),
    ("shipment-service", "api", "Inbound shipment processing and tracking", "sre-shipment-service"),
]


async def seed_rbac(session: AsyncSession) -> None:
    perms = {p.code: p for p in (await session.scalars(select(Permission))).all()}
    for code, description in PERMISSIONS.items():
        if code not in perms:
            perm = Permission(code=code, description=description)
            session.add(perm)
            perms[code] = perm

    roles = {r.name: r for r in (await session.scalars(select(Role))).all()}
    for name, codes in ROLE_PERMISSIONS.items():
        role = roles.get(name)
        if role is None:
            role = Role(name=name, description=ROLE_DESCRIPTIONS[name])
            session.add(role)
        role.permissions = [perms[c] for c in sorted(codes)]
    await session.flush()


async def seed_services(session: AsyncSession) -> int:
    """Create any missing simulated logistics services. Returns how many were added."""
    existing = set((await session.scalars(select(Service.name))).all())
    added = 0
    for name, service_type, description, container in SERVICES:
        if name in existing:
            continue
        session.add(
            Service(
                name=name,
                service_type=service_type,
                description=description,
                container_name=container,
                managed=True,
            )
        )
        added += 1
    await session.flush()
    return added


async def seed_admin(session: AsyncSession, *, email: str, username: str, password: str) -> bool:
    """Create the admin if no user has this email. Returns True if created."""
    email = email.strip().lower()
    if await session.scalar(select(User.id).where(User.email == email)) is not None:
        return False
    role = await session.scalar(select(Role).where(Role.name == "admin"))
    if role is None:
        raise RuntimeError("Roles must be seeded before the admin account")
    user = User(
        email=email,
        username=username,
        password_hash=await hash_password_async(password),
        role=role,
    )
    session.add(user)
    await session.flush()
    await write_audit(
        session,
        actor_type=ActorType.SYSTEM,
        actor_id=None,
        action="user.seed_admin",
        entity_type="user",
        entity_id=str(user.id),
    )
    return True


async def run_seed(settings: Settings) -> None:
    async with SessionLocal() as session:
        await seed_rbac(session)
        services_added = await seed_services(session)
        created = await seed_admin(
            session,
            email=settings.admin_email,
            username=settings.admin_username,
            password=settings.admin_password,
        )
        await session.commit()
    if created and settings.admin_password.startswith("change-me"):
        logger.warning("Admin account created with the placeholder password; change it before sharing this instance")
    logger.info("Seed complete", extra={"admin_created": created, "services_added": services_added})