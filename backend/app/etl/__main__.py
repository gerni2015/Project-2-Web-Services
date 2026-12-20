"""`python -m app.etl`: actualiza cada fuente cuando le toca."""
import asyncio

from . import schedule

asyncio.run(schedule())
