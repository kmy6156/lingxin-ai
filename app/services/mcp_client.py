from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import os  # 逐行注释：导入当前文件需要的模块。
import re  # 逐行注释：导入当前文件需要的模块。
import sys  # 逐行注释：导入当前文件需要的模块。
from contextlib import asynccontextmanager  # 逐行注释：从 contextlib 导入当前文件需要的对象。
from typing import Any, AsyncIterator  # 逐行注释：从 typing 导入当前文件需要的对象。

from app.core.config import Settings  # 逐行注释：从 app.core.config 导入当前文件需要的对象。
from app.core.enums import RiskLevel  # 逐行注释：从 app.core.enums 导入当前文件需要的对象。


class McpToolError(RuntimeError):  # 逐行注释：定义 McpToolError 类。
    pass  # 逐行注释：占位语句，不执行实际操作。


class MindBridgeMcpToolClient:  # 逐行注释：定义 MindBridgeMcpToolClient 类。
    def __init__(self, settings: Settings):  # 逐行注释：定义函数 __init__。
        self.settings = settings  # 逐行注释：设置或更新 settings 的值。

    async def handle_report(self, report_id: int, risk_level: str | None) -> list[str]:  # 逐行注释：定义异步函数 handle_report。
        # 队列关闭时走 MCP 工具链：先写 Excel，中高风险建个案，高风险发预警。
        try:  # 逐行注释：开始捕获可能出现的异常。
            async with self._session() as session:  # 逐行注释：异步进入上下文管理器并自动处理资源。
                results = [  # 逐行注释：设置或更新 results 的值。
                    await self._call_tool(session, "mindbridge_excel_report", {"report_id": report_id}),  # 逐行注释：等待异步操作完成。
                ]  # 逐行注释：结束当前多行表达式。
                case_id = None  # 逐行注释：设置或更新 case_id 的值。
                if risk_level in {RiskLevel.MEDIUM.value, RiskLevel.HIGH.value}:  # 逐行注释：满足条件时进入该分支。
                    case_result = await self._call_tool(session, "mindbridge_case_create", {"report_id": report_id})  # 逐行注释：设置或更新 case_result 的值。
                    results.append(case_result)  # 逐行注释：调用 append 完成当前操作。
                    case_id = self._extract_case_id(case_result)  # 逐行注释：设置或更新 case_id 的值。
                if risk_level == RiskLevel.HIGH.value:  # 逐行注释：满足条件时进入该分支。
                    if case_id is None:  # 逐行注释：满足条件时进入该分支。
                        raise McpToolError("高风险报告已创建，但无法解析 caseId，预警未发送")  # 逐行注释：抛出异常并中断当前流程。
                    results.append(await self._call_tool(session, "mindbridge_alert_send", {"case_id": case_id}))  # 逐行注释：调用 append 完成当前操作。
                return results  # 逐行注释：返回当前计算结果。
        except McpToolError:  # 逐行注释：处理指定异常情况。
            raise  # 逐行注释：执行当前业务语句。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            raise McpToolError(f"MCP 工具调用异常：{type(exc).__name__}: {exc}") from exc  # 逐行注释：抛出异常并中断当前流程。

    @asynccontextmanager  # 逐行注释：为下面的定义应用装饰器。
    async def _session(self) -> AsyncIterator[Any]:  # 逐行注释：定义异步函数 _session。
        # 通过 stdio 启动同项目内的 MCP server，复用同一套工具实现。
        try:  # 逐行注释：开始捕获可能出现的异常。
            from mcp import ClientSession, StdioServerParameters  # 逐行注释：从 mcp 导入当前文件需要的对象。
            from mcp.client.stdio import stdio_client  # 逐行注释：从 mcp.client.stdio 导入当前文件需要的对象。
        except ImportError as exc:  # 逐行注释：处理指定异常情况。
            raise McpToolError("缺少 mcp 依赖，无法通过 MCP 调用 聆心AI 工具") from exc  # 逐行注释：抛出异常并中断当前流程。

        project_root = self.settings.project_root  # 逐行注释：设置或更新 project_root 的值。
        env = os.environ.copy()  # 逐行注释：设置或更新 env 的值。
        python_path = env.get("PYTHONPATH")  # 逐行注释：设置或更新 python_path 的值。
        # 子进程需要能 import app.*，因此把项目根目录注入 PYTHONPATH。
        env["PYTHONPATH"] = str(project_root) if not python_path else f"{project_root}{os.pathsep}{python_path}"  # 逐行注释：设置或更新 env["PYTHONPATH"] 的值。

        server = StdioServerParameters(  # 逐行注释：设置或更新 server 的值。
            command=sys.executable,  # 逐行注释：设置或更新 command 的值。
            args=["-m", "app.mcp_tools.server"],  # 逐行注释：设置或更新 args 的值。
            env=env,  # 逐行注释：设置或更新 env 的值。
            cwd=str(project_root),  # 逐行注释：设置或更新 cwd 的值。
        )  # 逐行注释：结束当前多行表达式。
        async with stdio_client(server) as (read_stream, write_stream):  # 逐行注释：异步进入上下文管理器并自动处理资源。
            async with ClientSession(read_stream, write_stream) as session:  # 逐行注释：异步进入上下文管理器并自动处理资源。
                await session.initialize()  # 逐行注释：等待异步操作完成。
                yield session  # 逐行注释：向调用方产出一段结果。

    async def _call_tool(self, session: Any, name: str, arguments: dict[str, Any]) -> str:  # 逐行注释：定义异步函数 _call_tool。
        # MCP 调用结果统一转换成文本，isError 时升级为业务异常。
        result = await session.call_tool(name, arguments=arguments)  # 逐行注释：设置或更新 result 的值。
        message = self._result_message(result)  # 逐行注释：设置或更新 message 的值。
        if getattr(result, "isError", False):  # 逐行注释：满足条件时进入该分支。
            raise McpToolError(f"{name} 调用失败：{message}")  # 逐行注释：抛出异常并中断当前流程。
        return message  # 逐行注释：返回当前计算结果。

    def _result_message(self, result: Any) -> str:  # 逐行注释：定义函数 _result_message。
        parts = []  # 逐行注释：设置或更新 parts 的值。
        for item in getattr(result, "content", []) or []:  # 逐行注释：遍历集合并逐项处理。
            text = getattr(item, "text", None)  # 逐行注释：设置或更新 text 的值。
            parts.append(text if text is not None else str(item))  # 逐行注释：调用 append 完成当前操作。
        if parts:  # 逐行注释：满足条件时进入该分支。
            return "\n".join(parts)  # 逐行注释：返回当前计算结果。
        structured = getattr(result, "structuredContent", None)  # 逐行注释：设置或更新 structured 的值。
        return str(structured if structured is not None else result)  # 逐行注释：返回当前计算结果。

    def _extract_case_id(self, message: str) -> int | None:  # 逐行注释：定义函数 _extract_case_id。
        # case 创建工具返回 caseId=...，高风险预警需要用它继续调用 alert_send。
        match = re.search(r"caseId=(\d+)", message)  # 逐行注释：设置或更新 match 的值。
        return int(match.group(1)) if match else None  # 逐行注释：返回当前计算结果。
