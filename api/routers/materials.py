import sqlite3

from fastapi import APIRouter, Depends

from api.deps import get_db
from api.schemas.categories import CategoryAssign
from api.schemas.materials import MaterialCostSet, MaterialCostCorrection, MaterialCreate, MaterialOut, MaterialUpdate
from db.errors import NotFoundError
from db.materials import (
    add_material,
    deactivate_material,
    get_low_stock_materials,
    get_material,
    list_materials,
    reactivate_material,
    set_material_category,
    correct_material_cost,
    set_material_cost,
    update_material,
)

router = APIRouter(tags=["materials"])


@router.get("/materials", response_model=list[MaterialOut])
def read_materials(
    active_only: bool = True, conn: sqlite3.Connection = Depends(get_db)
) -> list[MaterialOut]:
    return [MaterialOut.model_validate(m) for m in list_materials(conn, active_only)]


# Registered before /materials/{material_id} so "low-stock" is never treated
# as a material_id. Without threshold: each material's own rule (stock <= 0 or
# <= min_stock), most urgent first. With threshold: the legacy flat cut-off.
@router.get("/materials/low-stock", response_model=list[MaterialOut])
def read_low_stock_materials(
    threshold: float | None = None, conn: sqlite3.Connection = Depends(get_db)
) -> list[MaterialOut]:
    return [
        MaterialOut.model_validate(m) for m in get_low_stock_materials(conn, threshold)
    ]


@router.get("/materials/{material_id}", response_model=MaterialOut)
def read_material(
    material_id: int, conn: sqlite3.Connection = Depends(get_db)
) -> MaterialOut:
    return build_material(conn, material_id)


def build_material(conn: sqlite3.Connection, material_id: int) -> MaterialOut:
    material = get_material(conn, material_id)
    if material is None:
        raise NotFoundError(f"Material with id {material_id} does not exist")
    return MaterialOut.model_validate(material)


@router.post("/materials", response_model=MaterialOut, status_code=201)
def create_material(
    body: MaterialCreate, conn: sqlite3.Connection = Depends(get_db)
) -> MaterialOut:
    material_id = add_material(
        conn,
        name=body.name,
        type=body.type,
        unit_cost=body.unit_cost,
        cost_per=body.cost_per,
        unit=body.unit,
        initial_stock=body.initial_stock,
        category_id=body.category_id,
        min_stock=body.min_stock,
    )
    return build_material(conn, material_id)


@router.patch("/materials/{material_id}", response_model=MaterialOut)
def patch_material(
    material_id: int,
    body: MaterialUpdate,
    conn: sqlite3.Connection = Depends(get_db),
) -> MaterialOut:
    update_material(conn, material_id, **body.model_dump(exclude_unset=True))
    return build_material(conn, material_id)


@router.post("/materials/{material_id}/cost", response_model=MaterialOut)
def set_cost(
    material_id: int,
    body: MaterialCostSet,
    conn: sqlite3.Connection = Depends(get_db),
) -> MaterialOut:
    """«ثبت بها»: only while the material's unit_cost is 0; no stock movement."""
    set_material_cost(conn, material_id, body.unit_cost)
    return build_material(conn, material_id)


@router.post("/materials/{material_id}/cost-correction", response_model=MaterialOut)
def correct_cost(
    material_id: int,
    body: MaterialCostCorrection,
    conn: sqlite3.Connection = Depends(get_db),
) -> MaterialOut:
    """«اصلاح بها»: replaces the current cost; 409 COST_CHANGED if it is no longer expected_unit_cost."""
    correct_material_cost(conn, material_id, body.unit_cost, body.expected_unit_cost)
    return build_material(conn, material_id)


@router.post("/materials/{material_id}/deactivate", response_model=MaterialOut)
def deactivate(
    material_id: int, conn: sqlite3.Connection = Depends(get_db)
) -> MaterialOut:
    # deactivate_material doesn't check existence; build_material 404s instead.
    deactivate_material(conn, material_id)
    return build_material(conn, material_id)


@router.post("/materials/{material_id}/reactivate", response_model=MaterialOut)
def reactivate(
    material_id: int, conn: sqlite3.Connection = Depends(get_db)
) -> MaterialOut:
    # reactivate_material doesn't check existence; build_material 404s instead.
    reactivate_material(conn, material_id)
    return build_material(conn, material_id)


@router.patch("/materials/{material_id}/category", response_model=MaterialOut)
def update_category(
    material_id: int,
    body: CategoryAssign,
    conn: sqlite3.Connection = Depends(get_db),
) -> MaterialOut:
    set_material_category(conn, material_id, body.category_id)
    return build_material(conn, material_id)
