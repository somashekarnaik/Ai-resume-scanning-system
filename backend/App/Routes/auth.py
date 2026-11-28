from fastapi import (
    APIRouter,
    Header,
    HTTPException,
    status,
)

from ..schemas import (
    RegisterRequest,
    LoginRequest
)

from ..database import (
    create_user,
    create_session,
    delete_session,
    get_user
)


router = APIRouter(
    prefix="/api/auth",
    tags=["Authentication"]
)


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(
    data: RegisterRequest
):
    user_id = create_user(
        data.name,
        data.email,
        data.password
    )

    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered."
        )

    return {
        "message": "Registration successful.",
        "user_id": user_id
    }


@router.post("/login")
def login(
    data: LoginRequest
):
    user = get_user(
        data.email,
        data.password
    )

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password."
        )

    session_token = create_session(user["id"])
    return {
        "message": "Login successful.",
        "user_id": user["id"],
        "name": user["name"],
        "session_token": session_token,
    }


@router.post("/logout")
def logout(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid login session is required.",
        )

    delete_session(authorization.removeprefix("Bearer "))
    return {"message": "Logout successful."}
