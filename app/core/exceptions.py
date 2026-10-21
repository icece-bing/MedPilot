"""后端统一异常类型。"""


class ApplicationError(RuntimeError):
    """可以由 API/界面层转换为用户可理解错误的应用异常。"""


class ExternalServiceError(ApplicationError):
    """Neo4j、Ollama 等外部依赖调用失败。"""


class ModelLoadError(ApplicationError):
    """本地模型或权重加载失败。"""


class ModelInferenceError(ApplicationError):
    """本地模型已经加载，但单次推理失败。"""


class ConflictError(ApplicationError):
    """唯一键、状态等业务约束冲突。"""


class NotFoundError(ApplicationError):
    """业务对象不存在或不属于当前用户。"""


class AuthenticationError(ApplicationError):
    """用户名或密码校验失败。"""


class AuthorizationError(ApplicationError):
    """用户已经登录，但没有执行该操作的权限。"""
