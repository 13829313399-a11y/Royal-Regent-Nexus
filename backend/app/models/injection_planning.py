from app.db import Base
from app.models.injection_planning_schema_0205 import define_tables
from app.models.injection_planning_schema_0206 import add_allocations

from app.models.injection_planning_schema_0207 import add_schedule

from app.models.injection_planning_schema_0208 import add_optimizer

from app.models.injection_planning_schema_0209 import add_solver_images

from app.models.injection_planning_schema_0210 import add_dispatch

tables = define_tables(Base.metadata)
tables.update(add_allocations(Base.metadata))
tables.update(add_schedule(Base.metadata))
tables["solver_jobs"] = add_optimizer(Base.metadata)
tables["solver_images"] = add_solver_images(Base.metadata)
tables["solver_dispatch"] = add_dispatch(Base.metadata)
