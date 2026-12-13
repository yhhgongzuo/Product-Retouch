"""阿辉的产品精修 V3.3：主窗口四宫格出样、选图及单张高清收件。"""
import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


GRIDS = {"G1": ("01", "02", "03", "04"), "G2": ("05", "06", "07", "08")}
POSITIONS = ("左上", "右上", "左下", "右下")
WHITE_BACKGROUND = (
    "每格独立执行背景要求。凡纯色底，含仅有人手、道具、无缝台面的画面，背景留白从中心到四边必须均匀纯白"
    "（#FFFFFF，RGB 255,255,255）。禁止灰白、米白、偏色、渐变、暗角、雾感、背景纹理及大面积投影。"
    "只有实际接触处可有窄而淡的自然接触影，迅速过渡到纯白。保留商品本身的明暗与材质，"
    "白色、浅色和半透明商品靠轮廓光、折射和边缘层次塑形，禁止压暗背景或漂白商品。"
)
QUALITY = (
    "商业摄影最高力度新品精修，照片级真实3D渲染质感。中长焦透视，大柔光、轮廓光和补光分材质塑形，"
    "保留真实微纹理、倒角、透明度、自然接触阴影。清除灰尘、污渍、指纹、划痕、环境杂影和拍摄雾感，保留设计纹理与真实工艺缝。"
    "严格依实拍保留外形、部件数量及连接、固有色、图案方向、印花人物、Logo、文字笔画、数字、刻度和相对位置。"
    "不可读小字保持原有可见程度，不猜写。禁止虚构未知面、功能和配件，禁止添加广告字、水印或标注。"
)


def start(folder):
    plan = read(folder / "plan.json")
    sources = plan["sources"]
    require(plan["identity"].strip(), "缺少同款实物特征")
    require(sources, "必须提供真实产品原照路径")
    for label, path in sources.items():
        source = Path(path).resolve(strict=True)
        with Image.open(source) as im:
            im.verify()
        sources[label] = str(source)
    shots = {}
    for index, shot in enumerate(plan["shots"], 1):
        key = shot.get("id", f"{index:02}")
        require(key in GRIDS["G1"] + GRIDS["G2"] and key not in shots, "编号须为不重复的 01–08")
        for field in ("view", "evidence", "edit", "detail"):
            require(shot[field].strip(), f"{key} 缺少 {field}")
        refs = shot["refs"]
        require(isinstance(refs, list) and 1 <= len(refs) <= 4 and all(k in sources for k in refs), f"{key} 须关联 1–4 张实拍")
        require(len({sources[k] for k in refs}) == len(refs), f"{key} 参考图重复")
        require(all(shot["view"].strip() != s["view"].strip() for s in shots.values()), "画面任务重复")
        background = shot.setdefault("background", "white")
        require(background == "white" or (key in ("07", "08") and background == "scene"),
                f"{key} 默认使用 white，仅 07、08 的真实环境可使用 scene")
        shots[key] = shot
    jobs = {}
    if plan.get("direct_scope", "").strip():
        require(shots, "缺少用户直接指定的画面")
        jobs = {key: {"shot": key, "status": "ready"} for key in shots}
    else:
        require(len(shots) == 8, "两张四宫格需完整策划 01–08")
        for grid, members in GRIDS.items():
            refs = list(dict.fromkeys(k for key in members for k in shots[key]["refs"]))
            require(len(refs) <= 5, f"{grid} 共用实拍请精选五张以内")
            jobs[grid] = {"refs": refs, "status": "ready"}
    out = Path("outputs").resolve() / folder.name
    out.mkdir(parents=True, exist_ok=False)
    return {"version": "3.3", "identity": plan["identity"], "sources": sources,
            "shots": shots, "jobs": jobs, "out": str(out), "selection": []}


def background_mode(key, shot):
    if key <= "06":
        return "white"
    # V3.1 的互动图没有背景字段，可能已包含真实场景。
    return shot.get("background", "legacy")


def framing(key, shot):
    if key <= "03":
        return "纯白底，商品独立完整入画，长边占本画面80%–88%。"
    if key <= "06":
        return "纯白底，只拍一个卖点，微距保留相邻连接关系。"
    backdrop = {
        "white": "本画面强制纯白底 #FFFFFF，手或道具周围保持纯白。",
        "scene": "本画面保留指定的真实应用环境及其自然光色，若简化为纯色底则必须纯白。",
        "legacy": "有可辨认的实际环境时保留场景，否则用纯白底 #FFFFFF。",
    }
    return backdrop[background_mode(key, shot)] + "真实使用互动，手部、道具比例、接触和遮挡合理。"


def describe(key, shot):
    return (f"{shot['view']}。{framing(key, shot)}参考 {', '.join(shot['refs'])}，"
            f"{shot['evidence']}。{shot['edit']}。{shot['detail']}")


def quadrant(grid, key, size):
    row, col = divmod(GRIDS[grid].index(key), 2)
    side = size // 2
    left, top = col * (size - side), row * (size - side)
    return left, top, left + side, top + side


def numbered(rgb, grid, dest):
    preview = rgb.copy()
    draw = ImageDraw.Draw(preview)
    radius = max(2, round(rgb.width * .024))
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", round(radius * 1.25))
    except OSError:
        try:
            font = ImageFont.truetype("arialbd.ttf", round(radius * 1.25))
        except OSError:
            font = ImageFont.load_default()
    for key in GRIDS[grid]:
        left, top, _, _ = quadrant(grid, key, rgb.width)
        x, y = left + 2 * radius, top + 2 * radius
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill="#20242A")
        digit = str(int(key))
        a, b, c, d = draw.textbbox((0, 0), digit, font=font)
        draw.text((x - (a+c)/2, y - (b+d)/2), digit, font=font, fill="white")
    save_png(preview, dest)


def select(state, values, redo):
    jobs = state["jobs"]
    require(all(g in jobs and jobs[g]["status"] in ("saved", "failed") for g in GRIDS),
            "请先收齐小样或记录实际缺件")
    require(not any(j["status"] in ("ready", "running") for j in jobs.values()), "上次选图仍在处理中，请续接")
    raw = re.sub(r"0([1-8])", r"\1", " ".join(values))
    require(raw == "all" or re.fullmatch(r"[1-8,，、\s]+", raw), "请选择 1–8 或 all")
    digits = "12345678" if raw == "all" else re.findall("[1-8]", raw)
    require(digits, "缺少选中的编号")
    selected = []
    for digit in dict.fromkeys(digits):
        key = "0" + digit
        grid = "G1" if key in GRIDS["G1"] else "G2"
        require(jobs[grid]["status"] == "saved", f"{key} 缺少已收件的小样")
        versions = [name for name, job in jobs.items() if job.get("shot") == key]
        if versions and not redo:
            selected.append(versions[-1])
            continue
        name = f"{key}-v{len(versions)+1}" if versions else key
        jobs[name] = {"shot": key, "grid": grid, "status": "ready"}
        selected.append(name)
    state["selection"] = selected


def dispatch(folder, state):
    jobs = state["jobs"]
    for key, job in jobs.items():
        if job["status"] == "running":
            return {"pending": key, "save_as": job["target"]}
    for name, job in jobs.items():
        if job["status"] == "ready":
            break
    else:
        return {"waiting": "select" if "G1" in jobs and not state["selection"] else "finished"}
    grid = name in GRIDS
    shots = state["shots"]
    refs = job["refs"] if grid else shots[job["shot"]]["refs"]
    paths = [state["sources"][k] for k in refs]
    for path in paths:
        require(Path(path).is_file(), f"缺少产品实拍，暂停并找回原件：{path}")
    lines = ["同一件商品：" + state["identity"], QUALITY, WHITE_BACKGROUND]
    if grid:
        lines.append("只生成一张1:1不透明方形照片合集，严格等分为2×2四格，横纵边界各在50%。"
                     "无边框无间距，禁止编号、格名、分隔线和跨格。只统一商品固有色、质感、精修力度和主光方向。"
                     "场景格的环境色、明暗、阴影不得影响任何纯白底格。")
        for pos, key in zip(POSITIONS, GRIDS[name]):
            lines.append(pos + "：" + describe(key, shots[key]))
    else:
        key = job["shot"]
        if "grid" in job:
            source = jobs[job["grid"]]
            clean = Path(source["file"])
            require(clean.is_file(), "找回无编号四宫格后继续")
            clip = folder / f"{name}-crop.png"
            # release 后复用本次裁片。旧任务已在四宫格收件时处理过底色。
            if not job.get("paths") or not clip.is_file():
                with Image.open(clean) as im:
                    crop = im.crop(quadrant(job["grid"], key, im.width))
                if background_mode(key, shots[key]) == "white" and not source.get("background"):
                    whiten_background(crop)
                save_png(crop, clip)
            paths.insert(0, str(clip))
            lines.append("图1是用户选定的无编号单格，继承其构图、景别、朝向、姿态与商品光影。"
                         "背景以本次背景要求为准。纯色底一律校正为 #FFFFFF，清除小样残留的灰底、偏色、暗角和渐变。"
                         "真实场景按本格要求保留原环境。"
                         "图2起是产品原始实拍。逐处对照实拍恢复图案、印刷、签名、文字、标识和结构细节，"
                         "冲突时商品事实以实拍为准。重绘为独立高清成品，不复制小样的失真、拼接边缘或低分辨率。")
        lines.extend([describe(key, shots[key]), "只生成一张1:1不透明高清单图，禁止拼图、编号和边框。"])
    offset = 2 if "grid" in job else 1
    lines.append("实拍对应关系：" + "，".join(f"图{i}={ref}" for i, ref in enumerate(refs, offset)))
    target = folder / f"{name}-original.png"
    require(not target.exists(), "已有原件，先核对任务状态")
    job.update(status="running", paths=paths, target=str(target), errors=[])
    return {"id": name, "save_as": str(target),
            "image_gen": {"prompt": "\n".join(lines), "referenced_image_paths": paths,
                          "transparent_background": False}}


def inspect(path):
    with Image.open(path) as src:
        image_format = src.format
        im = ImageOps.exif_transpose(src).convert("RGBA")
    rgb = im.convert("RGB")
    w, h = rgb.size
    failures = []
    if min(w, h) < 8:
        failures.append("回件过小")
    if w != h:
        failures.append("非正方形")
    if all(a == b for a, b in rgb.getextrema()):
        failures.append("纯色空图")
    if im.getchannel("A").getextrema()[0] != 255:
        failures.append("背景含透明像素")
    return rgb, {"format": image_format, "size": [w, h], "errors": failures, "digest": fingerprint(rgb)}


def fingerprint(rgb):
    return hashlib.sha256(str(rgb.size).encode() + rgb.tobytes()).hexdigest()


def duplicate(state, job, digest):
    if any(digest in (j.get("digest"), j.get("original_digest")) for j in state["jobs"].values()):
        return "与已交付图完全重复"
    for path in job["paths"]:
        with Image.open(path) as src:
            if fingerprint(ImageOps.exif_transpose(src).convert("RGB")) == digest:
                return "回件与输入图片完全相同"
    return ""


def background_samples(tile):
    # 在四边内侧取平坦的小块，避开格线。仅用多边共同支持的底色。
    side = tile.width
    radius = max(1, side // 100)
    samples = []
    for step in range(1, 10):
        pos = side * step // 10
        near, far = 2 * radius, side - 2 * radius
        for edge, (x, y) in enumerate(((pos, near), (pos, far), (near, pos), (far, pos))):
            patch = tile.crop((x - radius, y - radius, x + radius, y + radius))
            stats = ImageStat.Stat(patch)
            color = stats.median
            if min(color) >= 180 and max(color) - min(color) <= 24 and max(stats.stddev) <= 2:
                samples.append((edge, (x, y), color))
    if not samples:
        return []
    center = [sorted(channel)[len(samples) // 2] for channel in zip(*(s[2] for s in samples))]
    matches = [s for s in samples if max(abs(a - b) for a, b in zip(s[2], center)) <= 8]
    if len(matches) < 6 or len({s[0] for s in matches}) < 2:
        return []
    return matches


def whiten_background(tile):
    samples = background_samples(tile)
    if not samples:
        return
    colors = [s[2] for s in samples]
    if any(min(c) < 225 or max(c) - min(c) > 12 for c in colors):
        return

    # 只处理与边缘留白连通、颜色相近且平坦的区域，隔离轮廓、印字和阴影。
    mask = Image.new("L", tile.size, 255)
    for band, values in zip(tile.split(), zip(*colors)):
        low, high = min(values) - 5, max(values) + 5
        local_min = band.filter(ImageFilter.MinFilter(5))
        local_max = band.filter(ImageFilter.MaxFilter(5))
        spread = ImageChops.subtract(local_max, local_min)
        mask = ImageChops.darker(mask, band.point(lambda v: 255 if low <= v <= high else 0))
        mask = ImageChops.darker(mask, spread.point(lambda v: 255 if v <= 10 else 0))
    for _, point, _ in samples:
        if mask.getpixel(point) == 255:
            ImageDraw.floodfill(mask, point, 128)
    connected = mask.point(lambda v: 255 if v == 128 else 0)
    if connected.histogram()[255] < tile.width * tile.height * .02:
        return
    if all(low == 255 for low, _ in ImageStat.Stat(tile, connected).extrema):
        return
    # 过渡只向留白内部延伸，不让羽化覆盖商品。
    soft = connected.filter(ImageFilter.GaussianBlur(max(1, tile.width / 400)))
    tile.paste((255, 255, 255), (0, 0, *tile.size), ImageChops.darker(connected, soft))


def collect(state, key, job, reason=""):
    path = Path(job["target"])
    if not path.is_file():
        require(reason, "尚无回件，请先确认原任务状态")
        job["status"] = "failed"
        job["errors"].append(reason)
        return
    try:
        rgb, info = inspect(path)
    except (OSError, ValueError) as error:
        job["status"] = "failed"
        job["errors"].append(f"无法解码回件：{error}")
        return
    job["size"] = info["size"]
    errors = info["errors"]
    if reason:
        errors.append(reason)
    if not errors:
        problem = duplicate(state, job, info["digest"])
        if problem:
            errors.append(problem)
    dest = Path(state["out"])
    if errors:
        dest = dest / "文件异常"
        dest.mkdir(exist_ok=True)
    if key in GRIDS and not errors:
        file = path.parent / f"{key}-clean.png"
        preview = dest / f"小样-{key[-1]}.png"
        numbered(rgb, key, preview)
        job["preview"] = str(preview)
    else:
        file = dest / (key + ".png")
    original = path if not errors and key not in GRIDS and info["format"] == "PNG" else None
    save_png(rgb, file, original)
    job["file"] = str(file)
    if errors:
        job["status"] = "failed"
        job["errors"].extend(errors)
    else:
        job.update(status="saved", digest=info["digest"])


def save_png(rgb, file, original=None):
    if file.exists():
        require(inspect(file)[1]["digest"] == fingerprint(rgb), f"{file} 已有不同文件，禁止覆盖")
    else:
        tmp = file.with_suffix(".tmp")
        if original is not None:
            shutil.copyfile(original, tmp)
        else:
            rgb.save(tmp, format="PNG")
        tmp.rename(file)


def status(state):
    result = {"out": state["out"], "selection": state.get("selection", [])}
    for name, job in state["jobs"].items():
        path = job.get("preview") or job.get("file") or job.get("target")
        result[name] = [job["status"], path, job.get("size"), job.get("errors", [])]
        if job.get("background"):
            result.setdefault("background", {})[name] = job["background"]
    return result


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("start", "next", "status"):
        commands.add_parser(action)
    choice = commands.add_parser("select")
    choice.add_argument("numbers", nargs="+")
    choice.add_argument("--redo", action="store_true")
    for action in ("collect", "fail", "release"):
        cmd = commands.add_parser(action)
        cmd.add_argument("id")
        if action == "fail":
            cmd.add_argument("reason")
    return parser.parse_args()


def update(folder, args):
    file = folder / "state.json"
    if args.action == "start":
        require(not file.exists(), "任务已存在，使用 status 续接")
        state = start(folder)
    else:
        state = read(file)
    if args.action == "status":
        return status(state)
    if state.get("version") not in ("3.1", "3.2", "3.3"):
        require(args.action in ("collect", "fail"), "旧版任务仅可查询和收回原回件")
    result = None
    if args.action == "next":
        result = dispatch(folder, state)
    elif args.action == "select":
        select(state, args.numbers, args.redo)
    elif args.action != "start":
        job = state["jobs"].get(args.id)
        require(job and job["status"] == "running", "该编号没有在途任务")
        if args.action == "release":
            require(not Path(job["target"]).exists(), "已有回件，请收件")
            job["status"] = "ready"
        else:
            reason = args.reason.strip() if args.action == "fail" else ""
            require(args.action != "fail" or reason, "请说明失败原因")
            collect(state, args.id, job, reason)
    write(file, state)
    return result or status(state)


def main():
    args = arguments()
    folder = args.folder.resolve()
    if args.action == "status":
        result = update(folder, args)
    else:
        lock = folder / ".retouch.lock"
        try:
            lock.touch(exist_ok=False)
        except FileExistsError:
            raise SystemExit("同一任务正在写入，稍后查询 status") from None
        try:
            result = update(folder, args)
        finally:
            lock.unlink()
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
