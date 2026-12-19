from fastapi import FastAPI

from app.api import actions, auth, commands, sessions, students

app = FastAPI(title="Training Assistant Agent", version="0.1.0")
app.include_router(commands.router)
app.include_router(actions.router)
app.include_router(auth.router)
app.include_router(students.router)
app.include_router(sessions.router)


@app.get("/health")
def health():
    return {"ok": True}
