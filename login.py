"""Streamlit登录、注册和旧密码升级入口。

账号、角色和Argon2密码哈希统一保存在PostgreSQL。登录成功后调用
``webui.main``进入医疗问答界面。
"""

from __future__ import annotations

import uuid
from pathlib import Path

import streamlit as st
from PIL import Image

with Image.open(Path(__file__).resolve().parent / "img" / "medical-assistant-icon.png") as image:
    _PAGE_ICON = image.copy()

st.set_page_config(
    page_title="个人医疗助理",
    page_icon=_PAGE_ICON,
    layout="wide",
    initial_sidebar_state="expanded",
)

from sqlalchemy.exc import SQLAlchemyError

from app.core.exceptions import AuthenticationError, ConflictError
from app.database_services import database_services
from app.ui import apply_theme, render_auth_heading, render_brand
from webui import main


SESSION_DEFAULTS = {
    "logged_in": False,
    "admin": False,
    "usname": "",
    "user_id": "",
    "must_change_password": False,
}


def _initialize_session() -> None:
    for key, value in SESSION_DEFAULTS.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _clear_chat_state() -> None:
    for key in (
        "conversation_owner",
        "conversation_ids",
        "conversation_titles",
        "messages",
    ):
        st.session_state.pop(key, None)


def _set_authenticated_user(user) -> None:
    st.session_state.logged_in = True
    st.session_state.admin = any(role.code == "admin" for role in user.roles)
    st.session_state.usname = user.username
    st.session_state.user_id = str(user.id)
    st.session_state.must_change_password = user.must_change_password
    _clear_chat_state()


def login_page() -> None:
    """通过PostgreSQL中的Argon2哈希校验登录。"""

    render_auth_heading("登录")
    _, center, _ = st.columns([1.15, 1, 1.15])
    with center:
        with st.form("login_form"):
            st.markdown("#### 账号登录")
            username = st.text_input("用户名", value="", placeholder="请输入用户名")
            password = st.text_input("密码", value="", type="password", placeholder="请输入密码")
            submit = st.form_submit_button("登录", use_container_width=True)
        st.caption("医疗建议仅供健康管理参考，紧急情况请及时就医。")

    if not submit:
        return
    try:
        with database_services() as services:
            user = services.users.authenticate(username, password)
            _set_authenticated_user(user)
        st.success("登录成功！")
        st.rerun()
    except (AuthenticationError, ValueError):
        st.error("用户名或密码错误，请重新输入。")
    except SQLAlchemyError:
        st.error("业务数据库暂时不可用，请确认PostgreSQL服务已经启动。")


def register_page() -> None:
    """注册普通用户；管理员角色不能通过公开页面自助获得。"""

    render_auth_heading("注册")
    _, center, _ = st.columns([1.1, 1.1, 1.1])
    with center:
        with st.form("register_form"):
            st.markdown("#### 创建个人账号")
            new_username = st.text_input("设置用户名", value="")
            display_name = st.text_input("显示名称（可选）", value="")
            new_password = st.text_input("设置密码（至少8个字符）", value="", type="password")
            password_confirmation = st.text_input("确认密码", value="", type="password")
            register_submit = st.form_submit_button("注册", use_container_width=True)

    if not register_submit:
        return
    if new_password != password_confirmation:
        st.error("两次输入的密码不一致。")
        return
    try:
        with database_services() as services:
            user = services.users.register(
                new_username,
                new_password,
                display_name=display_name or None,
                role_code="user",
            )
        st.success(f"用户 {user.username} 注册成功，请返回登录。")
    except (ConflictError, ValueError) as exc:
        st.error(str(exc))
    except SQLAlchemyError:
        st.error("业务数据库暂时不可用，请确认PostgreSQL服务已经启动。")


def change_password_page() -> None:
    """阻止旧弱密码账号进入业务页面，直到密码升级完成。"""

    render_auth_heading("更新密码")
    _, center, _ = st.columns([1.1, 1.1, 1.1])
    with center:
        st.warning("该账号来自旧系统，请先把密码更新为至少8个字符。")
        with st.form("change_password_form"):
            current_password = st.text_input("当前密码", type="password")
            new_password = st.text_input("新密码（至少8个字符）", type="password")
            confirmation = st.text_input("确认新密码", type="password")
            submitted = st.form_submit_button("更新密码", use_container_width=True)

    if not submitted:
        return
    if new_password != confirmation:
        st.error("两次输入的新密码不一致。")
        return
    try:
        with database_services() as services:
            services.users.change_password(
                uuid.UUID(st.session_state.user_id),
                current_password,
                new_password,
            )
        st.session_state.must_change_password = False
        st.success("密码更新成功。")
        st.rerun()
    except (AuthenticationError, ValueError) as exc:
        st.error(str(exc))
    except SQLAlchemyError:
        st.error("业务数据库暂时不可用，请确认PostgreSQL服务已经启动。")


apply_theme()
_initialize_session()

if __name__ == "__main__":
    if not st.session_state.logged_in:
        with st.sidebar:
            render_brand()
            st.markdown('<div class="med-nav-caption">账号</div>', unsafe_allow_html=True)
            if "auth_mode" not in st.session_state:
                st.session_state.auth_mode = "登录"
            if st.button(
                "登录",
                key="show_login",
                type="primary" if st.session_state.auth_mode == "登录" else "secondary",
                use_container_width=True,
            ):
                st.session_state.auth_mode = "登录"
                st.rerun()
            if st.button(
                "注册",
                key="show_register",
                type="primary" if st.session_state.auth_mode == "注册" else "secondary",
                use_container_width=True,
            ):
                st.session_state.auth_mode = "注册"
                st.rerun()
            app_mode = st.session_state.auth_mode
        if app_mode == "登录":
            login_page()
        else:
            register_page()
    elif st.session_state.must_change_password:
        with st.sidebar:
            render_brand()
            if st.button("← 返回登录", use_container_width=True):
                st.session_state.clear()
                st.rerun()
        change_password_page()
    else:
        main(
            st.session_state.admin,
            st.session_state.usname,
            st.session_state.user_id,
        )
