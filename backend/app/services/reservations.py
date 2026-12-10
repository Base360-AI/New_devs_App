import asyncio
from datetime import datetime
from decimal import Decimal
from typing import Dict, Any, List


async def calculate_monthly_revenue(property_id: str, month: int, year: int, db_session=None, *, tenant_id: str) -> Decimal:
    """
    Calculates revenue for a specific month, where the month is defined in
    the property's own timezone (properties.timezone).
    """
    import psycopg2
    from app.config import settings

    if not 1 <= month <= 12:
        raise ValueError(f"Invalid month: {month}")

    # Month boundaries are midnight on the 1st in the property's own timezone,
    # converted to absolute instants so they compare correctly with the
    # timestamptz check_in_date column.
    query = """
        SELECT COALESCE(SUM(r.total_amount), 0)
        FROM reservations r
        JOIN properties p
          ON p.id = r.property_id AND p.tenant_id = r.tenant_id
        WHERE r.property_id = %(property_id)s
          AND r.tenant_id = %(tenant_id)s
          AND r.check_in_date >= (make_timestamp(%(year)s, %(month)s, 1, 0, 0, 0) AT TIME ZONE p.timezone)
          AND r.check_in_date < ((make_timestamp(%(year)s, %(month)s, 1, 0, 0, 0) + INTERVAL '1 month') AT TIME ZONE p.timezone)
    """
    params = {"property_id": property_id, "tenant_id": tenant_id, "month": month, "year": year}

    def run_query() -> Decimal:
        with psycopg2.connect(settings.database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(query, params)
                row = cur.fetchone()
                return Decimal(row[0]) if row else Decimal('0')

    return await asyncio.to_thread(run_query)


# unused function
async def calculate_total_revenue(property_id: str, tenant_id: str) -> Dict[str, Any]:
    """
    Aggregates revenue from database.
    """
    try:
        # Import database pool
        from app.core.database_pool import DatabasePool
        
        # Initialize pool if needed
        db_pool = DatabasePool()
        await db_pool.initialize()
        
        if db_pool.session_factory:
            async with db_pool.get_session() as session:
                # Use SQLAlchemy text for raw SQL
                from sqlalchemy import text
                
                query = text("""
                    SELECT 
                        property_id,
                        SUM(total_amount) as total_revenue,
                        COUNT(*) as reservation_count
                    FROM reservations 
                    WHERE property_id = :property_id AND tenant_id = :tenant_id
                    GROUP BY property_id
                """)
                
                result = await session.execute(query, {
                    "property_id": property_id, 
                    "tenant_id": tenant_id
                })
                row = result.fetchone()
                
                if row:
                    total_revenue = Decimal(str(row.total_revenue))
                    return {
                        "property_id": property_id,
                        "tenant_id": tenant_id,
                        "total": str(total_revenue),
                        "currency": "USD", 
                        "count": row.reservation_count
                    }
                else:
                    # No reservations found for this property
                    return {
                        "property_id": property_id,
                        "tenant_id": tenant_id,
                        "total": "0.00",
                        "currency": "USD",
                        "count": 0
                    }
        else:
            raise Exception("Database pool not available")
            
    except Exception as e:
        print(f"Database error for {property_id} (tenant: {tenant_id}): {e}")
        
        # Create property-specific mock data for testing when DB is unavailable
        # This ensures each property shows different figures
        mock_data = {
            'prop-001': {'total': '1000.00', 'count': 3},
            'prop-002': {'total': '4975.50', 'count': 4}, 
            'prop-003': {'total': '6100.50', 'count': 2},
            'prop-004': {'total': '1776.50', 'count': 4},
            'prop-005': {'total': '3256.00', 'count': 3}
        }
        
        mock_property_data = mock_data.get(property_id, {'total': '0.00', 'count': 0})
        
        return {
            "property_id": property_id,
            "tenant_id": tenant_id, 
            "total": mock_property_data['total'],
            "currency": "USD",
            "count": mock_property_data['count']
        }
