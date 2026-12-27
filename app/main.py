from pathlib import Path    #导入 `Path`，用于定位 `app/static` 静态文件目录。

from fastapi import FastAPI #导入 `FastAPI`，用于创建 ASGI 应用实例。
from fastapi.staticfiles import StaticFiles #导入 `StaticFiles`，用于挂载 HTML/CSS/JS 静态前端。

from app.api.routes import router   #导入 API 路由对象 `router`，后续挂载所有后端接口。
from app.core.bootstrap import create_schema, seed_data #导入 `create_schema` 和 `seed_data`，用于启动时建表和初始化演示数据。
from app.core.config import get_settings    #导入 `get_settings`，用于读取 `.env` 或默认配置。
from app.core.database import SessionLocal  #导入 `SessionLocal`，用于启动时创建数据库会话。
from app.services.tool_queue import get_tool_queue_worker   #导入 `get_tool_queue_worker`，用于启动后台工具队列 worker。


# FastAPI 应用工厂：集中挂载中间件、生命周期任务、API 路由和静态前端。
def create_app() -> FastAPI:    #`create_app()` 是应用工厂，集中负责中间件、生命周期、路由和静态前端。
    app = FastAPI(title="聆心AI Python", version="0.1.0")

    @app.middleware("http")#用 `@app.middleware("http")` 注册 HTTP 中间件。
    async def no_cache_frontend_assets(request, call_next):#定义异步中间件函数，`request` 是请求，`call_next` 是继续执行后续处理的函数。
        response = await call_next(request)#先让请求继续往后走，得到正常响应。
        path = request.url.path#取出请求路径。
        # 前端静态页在演示环境中经常被直接修改，禁用缓存便于刷新后立即看到更新。
        if path == "/" or path.endswith((".html", ".js", ".css")):#如果访问根路径、HTML、JS 或 CSS 文件，就认为它是前端静态资源。
            response.headers["Cache-Control"] = "no-store"#设置 `Cache-Control: no-store`，告诉浏览器不要缓存。
        return response

    @app.on_event("startup")#注册 FastAPI startup 事件。
    def startup() -> None:#定义启动时执行的函数。
        # 启动时保证数据库表和演示账号、内置知识库都已准备好。
        create_schema()#调用 `create_schema()`，用 SQLAlchemy ORM 创建表。
        db = SessionLocal()#创建数据库 Session。
        try:#用 `try/finally` 确保 `seed_data(db)` 执行后一定关闭数据库连接。
            seed_data(db)#`seed_data` 会创建默认账号，并同步 `app/knowledge/*.md` 到知识库。
        finally:
            db.close()
        # 工具队列负责把报告写 Excel、创建个案、发送预警，独立于学生端 SSE 回复。
        """
        按当前配置取得全局工具队列 worker。
        启动 worker 后台线程。
        把 worker 存进 `app.state`，方便 shutdown 时取出并停止。
        """
        worker = get_tool_queue_worker(get_settings())
        worker.start()
        app.state.tool_queue_worker = worker

    @app.on_event("shutdown")#注册 FastAPI shutdown 事件。
    def shutdown() -> None:#定义停机时执行的函数。
        # 停机时通知后台线程退出，避免测试或热重载时残留工作线程。
        worker = getattr(app.state, "tool_queue_worker", None)#从 `app.state` 里取出之前保存的 worker，没有则返回 `None`。
        if worker is not None:
            worker.stop()#调用 `worker.stop()`，通知线程退出并关闭线程池。

    app.include_router(router)#挂载 API 路由。注意它在静态文件挂载之前，所以 `/api/*` 不会被静态目录抢走。
    static_dir = Path(__file__).resolve().parent / "static"#计算 `app/static` 目录路径。
    # API 路由已先注册，剩余路径交给原生 HTML/CSS/JS 前端。
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")#把静态目录挂到 `/`，并允许自动寻找 `index.html`。
    return app


app = create_app()
