from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

from pathlib import Path  # 逐行注释：从 pathlib 导入当前文件需要的对象。

from app.core.config import Settings  # 逐行注释：从 app.core.config 导入当前文件需要的对象。


def finetuned_model_status(settings: Settings) -> dict:  # 逐行注释：定义函数 finetuned_model_status。
    # 返回本地微调模型文件状态，供前端/管理员确认 Ollama 资产是否就绪。
    root = settings.project_root  # 逐行注释：设置或更新 root 的值。
    model_dir = resolve_model_dir(settings)  # 逐行注释：设置或更新 model_dir 的值。
    gguf_path = model_dir / settings.finetuned_model_file  # 逐行注释：设置或更新 gguf_path 的值。
    modelfile_path = model_dir / "Modelfile"  # 逐行注释：设置或更新 modelfile_path 的值。
    return {  # 逐行注释：返回当前计算结果。
        "name": settings.finetuned_model_name,  # 逐行注释：提供当前集合或参数中的一个元素。
        "directory": str(model_dir.relative_to(root)) if model_dir.is_relative_to(root) else str(model_dir),  # 逐行注释：调用 str 完成当前操作。
        "ggufFile": settings.finetuned_model_file,  # 逐行注释：提供当前集合或参数中的一个元素。
        "ggufExists": gguf_path.exists(),  # 逐行注释：调用 exists 完成当前操作。
        "ggufSizeBytes": gguf_path.stat().st_size if gguf_path.exists() else 0,  # 逐行注释：调用 stat 完成当前操作。
        "modelfileExists": modelfile_path.exists(),  # 逐行注释：调用 exists 完成当前操作。
        "ollamaCreateCommand": f"scripts/create-finetuned-model.sh",  # 逐行注释：提供当前集合或参数中的一个元素。
    }  # 逐行注释：结束当前多行表达式。


def resolve_model_dir(settings: Settings) -> Path:  # 逐行注释：定义函数 resolve_model_dir。
    # 模型目录可配置绝对路径，也可相对项目根目录。
    path = Path(settings.finetuned_model_dir)  # 逐行注释：设置或更新 path 的值。
    return path if path.is_absolute() else settings.project_root / path  # 逐行注释：返回当前计算结果。
