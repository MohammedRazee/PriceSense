from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks, status
from sqlalchemy.orm import Session

from app.db.session import get_db, SessionLocal
from app.models.user import User
from app.models.product import Product
from app.models.tag import Tag
from app.schemas.product import ProductCreate, ProductRead, ProductUpdate
from app.schemas.tag import TagRead
from app.services.auth import get_current_user
from app.services.competitor_discovery import discover_for_product

router = APIRouter(tags=["Products"])


# ── Background wrapper ────────────────────────────────────────────────────────

async def _discover_for_product_task(product_id: int) -> None:
    db: Session = SessionLocal()
    try:
        product = db.query(Product).filter(Product.id == product_id).first()
        if product:
            await discover_for_product(product, db)
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(
            "Background discovery failed for product %d: %s", product_id, e
        )
    finally:
        db.close()


# ── Tag helper ────────────────────────────────────────────────────────────────

def _attach_category_tag(product: Product, category: str, db: Session) -> None:
    """Find or create a Tag for the category name and attach it to the product."""
    category = category.strip()
    if not category:
        return
    tag = db.query(Tag).filter(Tag.name == category).first()
    if not tag:
        tag = Tag(name=category)
        db.add(tag)
        db.flush()
    if tag not in product.tags:
        product.tags.append(tag)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/tags", response_model=list[TagRead])
def list_tags(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tags = (
        db.query(Tag)
        .join(Tag.products)
        .filter(Product.owner_id == current_user.id)
        .distinct()
        .order_by(Tag.name)
        .all()
    )
    return tags


@router.post("/", response_model=ProductRead, status_code=status.HTTP_201_CREATED)
def create_product(
    payload: ProductCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    product = Product(
        name=payload.name,
        sku=payload.sku,
        description=payload.description,
        our_price=payload.our_price,
        site_id=payload.site_id,
        owner_id=current_user.id,
    )
    db.add(product)
    db.flush()  # Get product.id before attaching tags

    # Attach category as a tag if provided
    if payload.category:
        _attach_category_tag(product, payload.category, db)

    db.commit()
    db.refresh(product)
    return product


@router.get("/", response_model=list[ProductRead])
def list_products(
    tag: str | None = Query(default=None, description="Filter by tag name"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(Product).filter(Product.owner_id == current_user.id)
    if tag:
        q = q.join(Product.tags).filter(Tag.name == tag)
    return q.order_by(Product.created_at.desc()).all()


@router.get("/{product_id}", response_model=ProductRead)
def get_product(
    product_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    product = db.query(Product).filter(
        Product.id == product_id, Product.owner_id == current_user.id
    ).first()
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return product


@router.patch("/{product_id}", response_model=ProductRead)
def update_product(
    product_id: int,
    payload: ProductUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    product = db.query(Product).filter(
        Product.id == product_id, Product.owner_id == current_user.id
    ).first()
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    update_data = payload.model_dump(exclude_unset=True)
    category = update_data.pop("category", None)

    for field, value in update_data.items():
        setattr(product, field, value)

    if category:
        _attach_category_tag(product, category, db)

    db.commit()
    db.refresh(product)
    return product


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(
    product_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    product = db.query(Product).filter(
        Product.id == product_id, Product.owner_id == current_user.id
    ).first()
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    db.delete(product)
    db.commit()


@router.post("/{product_id}/discover", status_code=status.HTTP_202_ACCEPTED)
async def discover_competitors(
    product_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    product = db.query(Product).filter(
        Product.id == product_id, Product.owner_id == current_user.id
    ).first()
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    background_tasks.add_task(_discover_for_product_task, product_id)

    return {
        "message": "Competitor discovery started.",
        "product_id": product_id,
        "product_name": product.name,
    }
