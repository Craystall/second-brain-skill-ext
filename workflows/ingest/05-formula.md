> 阶段文件：由 `workflows/ingest.md` 拆分；只读取当前阶段。

### 6. 公式：转写为可计算的 Python 代码

> 目标：教材中每一个标量公式、经验关系式，在页面中都有一份**不依赖第三方库（仅标准库 `math`/`statistics` 等）即可运行**的 Python 实现，并配符号表与示例验算。禁止只留 LaTeX 或文字描述而不可计算。

#### 6.1 转写规则

1. **保留原式**：先给出教材原式（LaTeX 行内/块级，或文字表达式），注明教材公式号 / 所在页码。
2. **符号表**：列出每个符号的含义、单位、默认值 / 取值范围；系数区间要写清上下限。
3. **Python 函数**：
   - 函数签名带类型注解；参数名用完整英文/拼音，避免单字母与代码变量混淆（符号可在 docstring 中对照）。
   - 教材给出的是区间系数（如 $F_y=(0.15\sim0.7)F_z$）时，函数返回区间 `(下限, 上限)` 元组，或提供 `coefficient` 参数并在 docstring 标注合法区间；不要把区间近似成单一默认值。
   - 单位换算显式写进代码（如进给功率项 `/1000`、功率量纲 $10^{-3}$），并在注释中说明换算依据。
   - 输入做基本校验（非负、系数区间），非法输入抛出 `ValueError`。
4. **示例验算**：用教材例题或典型工程数值给出输入、期望输出；代码中用 `print` 或断言呈现结果，结果与教材数据对照，偏差可解释。
5. **适用条件**：在代码块前后写明公式成立的前提、简化处理（如忽略进给功率项）与误差来源。

#### 6.2 页面内公式块模板

以教材"切削合力 / 切削功率"为例：

````markdown
## 计算公式

### 切削合力（atom: formula）

**原式**：$F_r = \sqrt{F_x^2 + F_y^2 + F_z^2}$（图 2-35，p.32 / PDF p.41）

**符号表**：

| 符号 | 含义 | 单位 | 备注 |
|------|------|------|------|
| $F_r$ | 切削合力 | N | 待求量 |
| $F_z$ | 主切削力（切向力） | N | |
| $F_x$ | 进给抗力（轴向力） | N | |
| $F_y$ | 背向力（径向力） | N | |

**分力经验比例**（$\kappa_r=45°,\ \lambda_s=0°,\ \gamma_o\approx15°$ 时）：
$F_y=(0.15\sim0.7)F_z$，$F_x=(0.1\sim0.6)F_z$，$F_r=(1.02\sim1.36)F_z$。

```python
import math

def cutting_resultant(fz: float, fx: float, fy: float) -> float:
    """切削合力 Fr = sqrt(Fx^2 + Fy^2 + Fz^2)。

    Args:
        fz: 主切削力 Fz，单位 N
        fx: 进给抗力 Fx，单位 N
        fy: 背向力 Fy，单位 N

    Returns:
        切削合力 Fr，单位 N
    """
    if min(fz, fx, fy) < 0:
        raise ValueError("切削分力不能为负")
    return math.sqrt(fx**2 + fy**2 + fz**2)


def force_ratios(fz: float) -> dict:
    """由 Fz 估算各分力与合力的经验区间（教材近似关系）。

    Returns:
        {"fy": (下限, 上限), "fx": (下限, 上限), "fr": (下限, 上限)}，单位 N
    """
    if fz < 0:
        raise ValueError("Fz 不能为负")
    return {
        "fy": (0.15 * fz, 0.70 * fz),
        "fx": (0.10 * fz, 0.60 * fz),
        "fr": (1.02 * fz, 1.36 * fz),
    }


# 示例验算：Fz = 2000 N
fz = 2000
ratios = force_ratios(fz)
fy_hi = ratios["fy"][1]
fx_hi = ratios["fx"][1]
print("Fr(上限组合) =", round(cutting_resultant(fz, fx_hi, fy_hi), 1), "N")
# 输出示例: Fr(上限组合) = 2720.3 N（落在 Fr ≈ 1.02~1.36 Fz 区间 2040~2720 N 内）
```

**适用条件**：直角自由切削；比例关系仅在给定刀具角度范围内近似成立，刀具参数、用量、工件材料不同时分力比例会在较大范围内变化。
````

#### 6.3 公式 JSON Schema（`formulas[]`）

```json
{
  "formula_id": "cutting-force__resultant",
  "atom_id": "cutting-force__resultant",
  "name": "切削合力",
  "latex": "F_r = \\sqrt{F_x^2 + F_y^2 + F_z^2}",
  "symbols": [
    { "symbol": "F_r", "meaning": "切削合力", "unit": "N", "role": "output" },
    { "symbol": "F_z", "meaning": "主切削力", "unit": "N", "role": "input" }
  ],
  "python": {
    "function": "cutting_resultant(fz, fx, fy)",
    "code": "import math\n...",
    "example": { "inputs": { "fz": 2000 }, "output": "2720.3 N（上限组合）" }
  },
  "scope": "直角自由切削；分力比例受刀具角度、用量、材料影响",
  "source_loc": { "section": "第二章 第四节", "page": "p.32 / PDF p.41", "locator": "图 2-35" }
}
```

#### 6.4 导出为独立可执行脚本（编译产物）

页面里的 ` ```python ` 块是**源**，脚本库是**编译产物**。收录收尾时统一导出，不要手抄：

```bash
python <skill-dir>/scripts/formula_export.py --wiki-dir KB_WIKI            # 默认输出到 <KB_ROOT>/tools/formulas
python <skill-dir>/scripts/formula_export.py --wiki-dir KB_WIKI --verify    # 导出后逐个跑 --demo 自检
```

- 切分口径：按 `### ` atom 切，**一个带 ```python 的 atom 出一个脚本**，文件名取函数名（重名时加页面前缀）；无 atom 的页面整体算一个。
- 脚本契约：`--demo` 用页面「示例验算 / 示例调用 / 覆盖表」的数值，`--func` 多函数切换，`--json` 机读输出；顶层 `print`/`assert` 演示语句会被剔除，导入、函数、模块常量保留。
- 覆盖表：页面示例没覆盖到的必填参数（区间系数、转速换算等），写进 `KB_WIKI/formula-overrides.json`（`{函数名: {参数: 值}}`），导出时自动读取；导出的「缺参清单」就是这张表要补的内容。
- 对账：导出会写 `KB_WIKI/exports/formula-scripts.json`（脚本目录 + 每个脚本的来源页与函数），lint 的 `formula_scripts` 检查据此核对「页面有公式、脚本库里没有」。

> 纪律：脚本库永远可重建，**不手改**；要改行为就改页面代码块或覆盖表，再重跑导出。
