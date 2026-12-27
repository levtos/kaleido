from dataclasses import dataclass, field

from kaleido.ports.interfaces import HomeAssistant, Receipt
from kaleido_sdk import Action, Execution, Manifest


@dataclass(frozen=True)
class Authority:
    owners: dict[str, str] = field(default_factory=dict)
    only_on: frozenset[str] = frozenset()
    services: dict[str, str] = field(default_factory=dict)

    def owner(self, entity: str) -> str:
        return self.owners.get(entity, "keiner")

    def covers(self, owner: str, entity: str, members: frozenset[str]) -> bool:
        """The owner needs every channel an action on this entity would reach."""
        return bool(members) and all(
            self.owner(member) == owner for member in members | {entity}
        )

    def check(
        self,
        manifest: Manifest,
        resource: str,
        action: Action,
        entity: str | None,
        ha: HomeAssistant,
    ) -> Receipt | None:
        owner = f"kaleido:{manifest.id}"
        if action.service not in manifest.resources.get(resource, ()):
            return Receipt(
                Execution.REJECTED, "Action is absent from the plugin manifest"
            )
        reason = getattr(ha, "rejections", {}).get(entity)
        if reason:
            return Receipt(Execution.REJECTED, reason)
        profile = getattr(ha, "permits", None)
        if action.data and (not profile or not profile(action, entity)):
            return Receipt(
                Execution.REJECTED, "Action parameters are outside the verified profile"
            )
        if action.service_only:
            if self.services.get(action.service) != owner:
                return Receipt(Execution.REJECTED, "No explicit service permission")
        else:
            if entity is None:
                return Receipt(Execution.NO_AUTHORITY, "Target is unresolved")
            members = ha.members(entity)
            if members is None:
                return Receipt(
                    Execution.REJECTED, "Indirect effects cannot be verified"
                )
            if not self.covers(owner, entity, members):
                return Receipt(
                    Execution.NO_AUTHORITY, "At least one target is outside authority"
                )
            if (members | {entity}) & self.only_on:
                if action.data or action.service != f"{entity.split('.')[0]}.turn_on":
                    return Receipt(Execution.REJECTED, "Target can only be switched on")
        if not ha.allows(action.service, entity):
            return Receipt(
                Execution.REJECTED,
                getattr(ha, "rejections", {}).get(
                    entity, "Action or target is outside the verified catalogue"
                ),
            )
        return None
