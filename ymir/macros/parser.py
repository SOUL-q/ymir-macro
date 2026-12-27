"""ymir: macros.parser."""

from ymir.discord.embeds import split_listen_args
from ymir.platform_input import pydirectinput


def _release_mouse():
    from ymir.macros import files
    for button in list(files._mouse_held):
        try:
            pydirectinput.mouseUp(button=button)
        except Exception:  # noqa: BLE001
            pass
    files._mouse_held.clear()


def parse_macro(text):
    """Pseudo-script text -> (meta dict, program, errors).
    program = list of nodes. A repeat node is ("repeat", count or None, [nodes], line); an if node is
    ("if", condition, [nodes when true], [nodes when false], line).
    errors = [(line number, message)] - empty when the script is fine.
    Indentation is optional: only the words on a line matter, never the spaces before them."""
    from ymir.macros import files
    from ymir.macros import syntax
    meta, errors = {}, []
    root = []
    stack = [(root, 0, "root", None)]   # (list the next node goes into, line that opened it, kind, node)
    for no, raw in enumerate(text.splitlines(), 1):
        line = syntax._strip_macro_comment(raw)
        if not line:
            continue
        m = files.MACRO_HEADER_RE.match(line)
        if m:
            field, value = m.group(1).lower(), m.group(2).strip()
            if field == "type":
                kind = files.normalize_macro_type(value)
                if kind is None:
                    errors.append((no, f"unknown type '{value}' - use: " + ", ".join(files.MACRO_TYPES)))
                else:
                    value = kind
            meta[field] = value
            continue
        parts = line.split()
        call = files.MACRO_CALL_RE.match(line)            # stop()
        if call:
            cmd, args = call.group(1).lower(), []
        else:
            cmd, args = parts[0].lower(), parts[1:]
        try:
            if cmd == "repeat":
                syntax._macro_args(cmd, args, 0, 1, "repeat [TIMES]  ...  end")
                times = syntax._macro_int(args[0], "times", 1, 100000) if args else None     # None = forever
                if len(stack) > files.MACRO_MAX_DEPTH:
                    raise syntax.MacroSyntaxError(f"blocks are nested more than {files.MACRO_MAX_DEPTH} deep")
                node = ("repeat", times, [], no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "repeat", node))
            elif cmd == "initial":
                syntax._macro_args(cmd, args, 0, 0, "initial  ...  end")
                if len(stack) > files.MACRO_MAX_DEPTH:
                    raise syntax.MacroSyntaxError(f"blocks are nested more than {files.MACRO_MAX_DEPTH} deep")
                node = ("initial", None, [], no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "initial", node))
            elif cmd == "step":
                name = line.split(None, 1)[1].strip() if args else ""
                node = ("step", name, [], no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "step", node))
                if not name:
                    raise syntax.MacroSyntaxError("'step' needs a name:  step NAME  ...  end")
            elif cmd == "if":
                err = None
                try:
                    cond = syntax._parse_condition(args)
                except syntax.MacroSyntaxError as e:
                    cond, err = None, e         # still opens a block, so its 'end' isn't a second error
                if len(stack) > files.MACRO_MAX_DEPTH and err is None:
                    err = syntax.MacroSyntaxError(f"blocks are nested more than {files.MACRO_MAX_DEPTH} deep")
                node = ("if", cond, [], [], no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "if", node))
                if err is not None:
                    raise err
            elif cmd == "listen":
                words, opts = split_listen_args(args)
                err, cond, every, cooldown = None, None, 1.0, 5.0
                try:
                    if any(k in ("listen", "together") for _b, _o, k, _n in stack):
                        raise syntax.MacroSyntaxError("'listen' can't be inside another 'listen' or a 'together'")
                    if len(stack) > files.MACRO_MAX_DEPTH:
                        raise syntax.MacroSyntaxError(f"blocks are nested more than {files.MACRO_MAX_DEPTH} deep")
                    cond = syntax._parse_condition(words)
                    every = syntax._macro_num(opts.get("every", "1"), "every", 0.2)
                    cooldown = syntax._macro_num(opts.get("cooldown", "5"), "cooldown")
                except syntax.MacroSyntaxError as e:
                    err = e                     # still opens a block, so its 'end' isn't a second error
                node = ("listen", cond, [], every, cooldown, no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "listen", node))
                if err is not None:
                    raise err
            elif cmd == "together":
                syntax._macro_args(cmd, args, 0, 1, "together [all|main]  ...  also [SECONDS]  ...  end")
                mode = args[0].lower() if args else "all"
                if mode not in ("all", "main"):
                    raise syntax.MacroSyntaxError("'together' can end when 'all' lanes are finished or "
                                           "when the first ('main') lane is - not '" + args[0] + "'")
                if len(stack) > files.MACRO_MAX_DEPTH:
                    raise syntax.MacroSyntaxError(f"blocks are nested more than {files.MACRO_MAX_DEPTH} deep")
                lane = [0.0, []]
                node = ("together", mode, [lane], no)
                stack[-1][0].append(node)
                stack.append((lane[1], no, "together", node))
            elif cmd == "schedule":
                syntax._macro_args(cmd, args, 1, 2, "schedule interval|clock [HOURS]  ...  end")
                mode, hours, err = args[0].lower(), 1.0, None
                try:
                    if mode not in ("interval", "clock"):
                        raise syntax.MacroSyntaxError("'schedule' takes interval or clock")
                    if len(args) == 2:
                        hours = syntax._macro_num(args[1], "hours", 0.01, 24)
                except syntax.MacroSyntaxError as e:
                    err = e
                node = ("schedule", mode, [], hours, no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "schedule", node))
                if err is not None:
                    raise err
            elif cmd == "also":
                syntax._macro_args(cmd, args, 0, 1, "also [SECONDS]   (seconds after the 'together' started)")
                if stack[-1][2] != "together":
                    raise syntax.MacroSyntaxError("'also' without a 'together' above it")
                _body, opened, _kind, node = stack[-1]
                if len(node[2]) >= files.MACRO_MAX_LANES:
                    raise syntax.MacroSyntaxError(f"a 'together' can run at most {files.MACRO_MAX_LANES} lanes at once")
                lane = [syntax._macro_num(args[0], "seconds") if args else 0.0, []]
                node[2].append(lane)
                stack[-1] = (lane[1], opened, "together", node)
            elif cmd == "else":
                syntax._macro_args(cmd, args, 0, 0, "else   (on its own line)")
                if stack[-1][2] == "else":
                    raise syntax.MacroSyntaxError("this 'if' already has an 'else'")
                if stack[-1][2] != "if":
                    raise syntax.MacroSyntaxError("'else' without an 'if' above it")
                _body, opened, _kind, node = stack[-1]
                stack[-1] = (node[3], opened, "else", node)
            elif cmd == "end":
                syntax._macro_args(cmd, args, 0, 0, "end   (on its own line)")
                if len(stack) == 1:
                    raise syntax.MacroSyntaxError("'end' without an 'if' or 'repeat' above it")
                stack.pop()
            else:
                parsed = syntax._parse_macro_command(cmd, args, line)
                stack[-1][0].append(parsed + (no,))
        except syntax.MacroSyntaxError as e:
            errors.append((no, str(e)))
    for _body, opened, kind, _node in stack[1:]:
        errors.append((opened, f"'{'if' if kind == 'else' else kind}' is never closed with 'end'"))
    return meta, root, sorted(errors)


def count_macro_nodes(nodes):
    total = 0
    for n in nodes:
        total += 1
        if n[0] in ("repeat", "listen", "step", "initial", "schedule"):
            total += count_macro_nodes(n[2])
        elif n[0] == "if":
            total += count_macro_nodes(n[2]) + count_macro_nodes(n[3])
        elif n[0] == "together":
            total += sum(count_macro_nodes(lane[1]) for lane in n[2])
    return total


def estimate_nodes(nodes):
    """(seconds, exact): about how long a parsed script takes - waits, holds, spams ... added up.
    exact is False when part of it has no fixed length (repeat forever, looking for pictures ...). Used for the timeline of 'together' blocks."""
    total, exact = 0.0, True
    for n in nodes:
        op = n[0]
        if op == "wait":
            total += (n[1] + n[2]) / 2
        elif op in ("hold", "spam"):
            total += n[2]
        elif op == "spamclick":
            total += n[1]
        elif op in ("press", "doubletap"):
            total += 0.15
        elif op == "recplay":
            total += n[1][-1][0] / 1000.0
        elif op == "reel":
            exact = False
        elif op == "imgclick":
            total += n[2]
            exact = False
        elif op == "if":
            a, ea = estimate_nodes(n[2])
            b, eb = estimate_nodes(n[3])
            total += max(a, b)
            exact = exact and ea and eb and abs(a - b) < 0.01
        elif op == "repeat":
            if n[1] is None:
                exact = False
            else:
                sec, ex = estimate_nodes(n[2])
                total += sec * n[1]
                exact = exact and ex
        elif op == "step":
            sec, ex = estimate_nodes(n[2])
            total += sec
            exact = exact and ex
        elif op == "together":
            info = together_timeline(n)
            total += info["total"]
            exact = exact and info["exact"]
        elif op in ("stop", "listen", "schedule", "waitgone"):
            exact = False
    return total, exact


def together_timeline(node):
    """A parsed 'together' node -> {'mode', 'lanes': [(start, length, exact)], 'total', 'exact',
    'overlap'} where overlap = seconds in which two or more lanes run at once."""
    lanes = []
    for delay, body in node[2]:
        sec, ex = estimate_nodes(body)
        lanes.append((delay, sec, ex))
    if node[1] == "main" and lanes:
        total = lanes[0][0] + lanes[0][1]
        spans = [(d, min(d + s, total)) for d, s, _e in lanes if d < total]
    else:
        total = max([d + s for d, s, _e in lanes] or [0.0])
        spans = [(d, d + s) for d, s, _e in lanes]
    points = sorted({p for sp in spans for p in sp})
    overlap = 0.0
    for a, b in zip(points, points[1:]):
        if sum(1 for x, y in spans if x <= a and y >= b) >= 2:
            overlap += b - a
    return {"mode": node[1], "lanes": lanes, "total": total, "overlap": overlap,
            "exact": all(e for _d, _s, e in lanes)}
