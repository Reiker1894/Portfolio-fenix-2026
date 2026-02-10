from db.database import get_engine
from db.schema import Base

if __name__ == "__main__":
    engine = get_engine()
    Base.metadata.create_all(engine)
    print("DB initialized (tables created).")
