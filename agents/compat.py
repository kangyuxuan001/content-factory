"""MS-Agent 兼容层。

集中处理第三方库之间的版本冲突，避免补丁散落在业务代码里。

当前处理的冲突
--------------
**httpx.Timeout 与 httpx2.Timeout 类型不兼容**

- ``ms-agent 1.7.0`` 内部（如 ``llm/openai_llm.py``）使用 ``import httpx``
  并以 ``httpx.Timeout(...)`` 构造客户端超时；
- 它依赖的 ``openai 3.65.x`` 传输层已迁移到 ``httpx2``，客户端初始化时会对
  超时对象做严格类型校验。

两边同时安装时，构造客户端会抛：

    TypeError: Invalid timeout: expected a number, `None`, a tuple or
    `httpx2.Timeout`, got <class 'httpx.Timeout'>

处理方式：把 ``httpx.Timeout`` 指向 ``httpx2.Timeout``。二者构造参数一致，
替换后框架产生的超时对象即可被 openai 接受。

调用时机
--------
在**创建 LLMAgent 之前**调用 :func:`apply`。幂等，可重复调用。

维护提示
--------
若将来升级 ``ms-agent`` 或 ``openai`` 后该冲突消失，可用环境变量
``DISABLE_HTTPX_SHIM=1`` 关闭本补丁，验证是否仍可运行。
"""

from __future__ import annotations

import os

_applied = False


def apply() -> bool:
    """应用兼容补丁。返回是否实际生效。"""
    global _applied

    if os.getenv('DISABLE_HTTPX_SHIM'):
        return False
    if _applied:
        return True

    try:
        import httpx
        import httpx2
    except ImportError:
        # 未同时安装两个包，说明不存在该冲突
        return False

    if httpx.Timeout is httpx2.Timeout:
        _applied = True
        return False

    httpx.Timeout = httpx2.Timeout  # type: ignore[assignment]
    _applied = True
    return True
