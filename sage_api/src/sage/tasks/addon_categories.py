from typing import Literal

from pydantic import BaseModel, Field

from sage.tasks.base import Task

KEY = "addon.categories"


class Category(BaseModel):
    category: Literal["sap_core", "industry_solution", "sap_optional", "partner_or_customer", "unknown"]
    confidence: Literal["high", "medium", "low"] = "medium"
    reason: str = Field("", max_length=300)


class SaveIn(BaseModel):
    categories: dict[str, Category]


class SaveOut(BaseModel):
    saved: list[str]


class SaveAddonCategories(Task):
    """Keeps the category judged for a component, so a later run rates it the same. No SAP access. The first one stands: an admin
    changes or removes it in Settings."""
    name, Input, Output = "addon.save_categories", SaveIn, SaveOut

    async def run(self, ctx, data):
        now = await ctx.settings.get(KEY)
        now = dict(now) if isinstance(now, dict) else {}
        new = {c: v.model_dump() for c, v in data.categories.items() if c not in now}
        if new:
            await ctx.settings.set(KEY, {**now, **new}, ctx.actor)
        return SaveOut(saved=sorted(new))
