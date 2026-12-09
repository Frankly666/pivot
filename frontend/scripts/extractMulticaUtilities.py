#!/usr/bin/env python3
"""Extract Multica's built utility rules needed by the vendored TSX port.

Donor: /workspace/multica/apps/web/.next/dev/static/chunks/
       apps_web_app_globals_css_1igg3k2-ikub5._.single.css
Output: frontend/src/vendor/multica/multica-utilities.css
Also emits the verbatim @layer theme / @layer properties / @layer base blocks
into multica-layers.css, and the donor's post-layer custom rules into
multica-components.css (only the ones whose selectors the port uses).

Method: no CSS is authored by hand. Split the donor's `@layer utilities`
block into top-level rule blocks and keep a block iff one of its selectors
matches a CSS-escaped className token collected from the vendored TSX and
from the Pivot right-drawer TSX that uses those classes. Blocks are then
emitted verbatim. `multica-port.css` imports these + the verbatim
`packages/ui/styles/{tokens,theme-variables}.css` (vendored copies).
"""
import re
from pathlib import Path

DONOR = Path('/workspace/multica/apps/web/.next/dev/static/chunks/apps_web_app_globals_css_1igg3k2-ikub5._.single.css')
ROOT = Path('/workspace/pivot-sa44-work')
VENDOR = ROOT / 'frontend/src/vendor/multica'
UTIL_OUT = VENDOR / 'multica-utilities.css'
LAYERS_OUT = VENDOR / 'multica-layers.css'
COMP_OUT = VENDOR / 'multica-components.css'

# Extra className tokens used by the port but written as string constants /
# cn() arguments rather than literal className="..." in vendored files.
# Lines starting with `#` are comments and are filtered out in class_tokens().
EXTRA_TOKENS = """
QUIET disabled:opacity-100 disabled:bg-muted disabled:text-faint-foreground
aria-disabled:opacity-100 aria-disabled:bg-muted aria-disabled:text-faint-foreground
animate-in fade-in slide-in-from-bottom-1 slide-in-from-left-1 zoom-in zoom-in-75
duration-300 fill-mode-both motion-reduce:animate-none animate-site-draw
animate-site-grow-x animate-site-grow-y transition-shadow
sticky bottom-0 z-10 bg-background pb-4 mt-4 -mb-5
before:pointer-events-none before:absolute before:inset-x-0 before:bottom-full
before:h-4 before:bg-gradient-to-t before:from-background before:to-transparent
max-h-[40vh] pointer-events-none opacity-60 hidden
right-2 top-2 w-[min(var(--issue-peek-width),calc(100%-1rem))]
rounded-xl shadow-[var(--floating-shadow)] ring-1 ring-floating-border
above-chat-launcher flex flex-col min-h-0 flex-1 overflow-hidden
h-12 shrink-0 items-center gap-2 border-b pr-2 pl-4 text-body
px-6 py-5 text-title-lg leading-snug font-semibold tracking-tight
mt-3 flex-wrap gap-1.5 mt-5 leading-relaxed mt-8 border-t pt-6
text-title-sm gap-3 px-4 pb-3 rounded-lg bg-card
h-9 px-1.5 pb-1 text-caption text-muted-foreground
inline-flex size-3.5 text-faint-foreground whitespace-nowrap text-info
bg-brand/5 rounded-md h-7
h-3.5 w-3.5 h-4 w-4 size-2.5 size-3 size-3.5 size-4 size-6 size-2 size-7
text-[10px] text-micro text-label text-body text-caption text-title-sm text-title-lg
rounded-sm rounded-md rounded-lg rounded-xl rounded-full rounded-xs rounded-t-[2px] rounded-[2px]
px-1.5 px-2 px-3 px-4 px-6 py-0.5 py-1.5 py-2 py-2.5 py-5 pt-2 pt-3 pt-6 pb-1 pb-2 pb-3 pb-4
mt-1 mt-1.5 mt-2.5 mt-3 mt-4 mt-5 mt-8 ml-6 ml-auto mr-2 mb-2.5 -mx-2 -space-x-1 -space-x-1.5
gap-0.5 gap-1 gap-1.5 gap-2 gap-2.5 gap-3 gap-x-1.5 gap-y-1
inset-x-0 -top-4 left-0 bottom-full right-0 top-1/2 -mt-5 -right-1 -top-1
flex-1 min-h-0 min-w-0 max-w-full max-h-[40vh] w-full w-fit h-full h-2 h-24 h-7 h-9
block inline-flex inline-block grid items-center items-start items-end justify-between justify-center justify-end
flex-wrap flex-col overflow-clip overflow-hidden overflow-y-auto overflow-visible truncate whitespace-nowrap
text-left text-right tabular-nums font-medium font-semibold leading-relaxed leading-snug tracking-tight
border border-t border-b border-dashed border-border border-foreground/40
ring-1 ring-2 ring-border ring-background ring-foreground/25 ring-[1.5px]
bg-card bg-background bg-muted bg-muted/30 bg-muted/60 bg-brand bg-brand/5 bg-destructive/60
bg-sky-500 bg-indigo-500 bg-current bg-primary text-white text-muted-foreground text-faint-foreground
text-foreground text-success text-info text-destructive fill-none fill-destructive fill-muted-foreground
stroke-destructive/60 stroke-brand origin-bottom origin-left shadow-[var(--surface-shadow)] shadow-lg
resize-none outline-none bg-transparent size-10 rounded-card size-6 size-3.5 min-w-4.5
placeholder:text-muted-foreground focus-visible:ring-2 ring-foreground/25
border-surface-border bg-surface text-surface-foreground rounded-card
# SA-58: "important" utilities the donor CommentCardImpl actually puts on <Card>.
# Tailwind's escape for a leading `!` is `\\!`; these rules must beat the Card's
# own py-4 / gap-4 defaults (see packages/views/issues/components/comment-card.tsx).
!py-0 !gap-0 !p-0 !pt-0 !pb-0 !px-0 !m-0 !rounded-none !bg-muted !block
!w-full !h-auto !size-3 !text-white !container
data-[size=sm]:gap-3 data-[size=sm]:rounded-lg data-[size=sm]:py-3
flex flex-col gap-4 overflow-hidden py-4 text-body has-data-[slot=card-footer]:pb-0

absolute relative sticky z-10 z-30 top-2 right-2 bottom-0 bottom-2 above-chat-launcher
pointer-events-none cursor-default cursor-pointer p-0.5 p-2 p-3 pt-1.5 py-0.5
grid-cols-[128px_1fr_24px] grid-cols-[repeat(auto-fill,minmax(min(15rem,100%),1fr))]
max-md:px-3 max-md:above-chat-launcher
ring-border ring-foreground/25 bg-brand/5
""".split()

def class_tokens():
    # EXTRA_TOKENS carries `#` comment lines alongside the whitespace-separated
    # class tokens; keep only real tokens (a donor utility selector always
    # starts with a letter, `[`, `-` or `!`).
    tokens = set(t for t in EXTRA_TOKENS
                 if not t.startswith('#') and re.fullmatch(r'[!A-Za-z\[\-][^\s]*', t))
    roots = [VENDOR, ROOT / 'frontend/src/features/mission']
    for root in roots:
        for f in root.rglob('*.tsx'):
            text = f.read_text()
            # all literal strings (className="", className={`...`}, cn("..."))
            for m in re.finditer(r'(["\'`])((?:(?!\1).)*)\1', text, re.S):
                s = m.group(2)
                if not re.fullmatch(r'(?:[A-Za-z0-9_:.\\[\\]/@()&#!,+\\-%=~$^>*\\-]+(?:\\s+|$))*', s):
                    continue
                for t in s.split():
                    if re.fullmatch(r'[A-Za-z0-9_:.\[\]/@()&#!,+\-%\'\"=~$^>*]+', t) and len(t) < 90:
                        tokens.add(t)
    return tokens

def escaped_selector(token):
    return '.' + ''.join(c if c.isalnum() or c in '-_' else '\\' + c for c in token)

def layer_bounds(lines, name):
    start = next(i for i,l in enumerate(lines) if l.strip() == f'@layer {name} {{')
    if lines[start+1].strip() == '' or lines[start+1].strip().endswith(';'):
        # @layer components; is a declaration
        pass
    end = next(i for i in range(start+1, len(lines)) if lines[i].rstrip() == '}')
    return start, end

def split_blocks(text):
    blocks, cur, depth = [], [], 0
    for line in text.splitlines(keepends=True):
        cur.append(line)
        depth += line.count('{') - line.count('}')
        if depth == 0 and cur:
            blocks.append(''.join(cur))
            cur = []
    return blocks

def main():
    lines = DONOR.read_text().splitlines(keepends=True)
    utils_start, utils_end = layer_bounds(lines, 'utilities')
    util = ''.join(lines[utils_start+1:utils_end])
    toks = class_tokens()
    frags = {escaped_selector(t) for t in toks}
    blocks = split_blocks(util)
    keep = [b for b in blocks if any(f in b for f in frags)]
    header = """/* Verbatim rule blocks extracted from Multica's built CSS:
 * apps/web/.next/dev/static/chunks/apps_web_app_globals_css_1igg3k2-ikub5._.single.css
 * by scripts/extractMulticaUtilities.py (selector-token filter, no authored CSS).
 * Import after multica-layers.css / tokens.css so @layer order matches the donor. */
@layer utilities {
"""
    UTIL_OUT.write_text(header + ''.join(keep) + '}\n')

    # layer blocks needed to define the vars the utilities read
    theme_s, theme_e = layer_bounds(lines, 'theme')
    props_s, props_e = layer_bounds(lines, 'properties')
    base_s, base_e = layer_bounds(lines, 'base')
    LAYERS_OUT.write_text(
        '/* Verbatim @layer theme / properties / base blocks from the donor CSS above. */\n'
        + ''.join(lines[theme_s:theme_e+1]) + '\n'
        + ''.join(lines[props_s:props_e+1]) + '\n'
        + ''.join(lines[base_s:base_e+1]) + '\n')

    # post-layer custom rules (outside @layer) referenced by the port:
    # .rich-text-editor, keyframes used by retained animation utilities, etc.
    tail = ''.join(lines[utils_end+1:])
    tail_blocks = split_blocks(tail)
    wanted = ['.rich-text-editor', '@keyframes enter', '@keyframes site-grow-x',
              '@keyframes site-grow-y', '@keyframes site-draw', '@property --tw-']
    comp = [b for b in tail_blocks if any(w in b for w in wanted)]
    COMP_OUT.write_text('/* Verbatim post-layer rules + @property/keyframes from the donor CSS above. */\n' + ''.join(comp))
    # Donor's .rich-text-editor is an unlayered custom rule; append it verbatim
    # to the utilities extract so one import carries the full port CSS.
    rich = next((b for b in comp if '.rich-text-editor {' in b), '')
    if rich and '.rich-text-editor {' not in UTIL_OUT.read_text():
        UTIL_OUT.write_text(UTIL_OUT.read_text() + '\n/* Verbatim unlayered donor rule */\n' + rich)

    missing = sorted(t for t in toks if escaped_selector(t) not in ''.join(keep))
    print(f'className tokens={len(toks)}; utility blocks kept={len(keep)}/{len(blocks)}; layers; components={len(comp)}')
    print(f'no donor utility rule for {len(missing)} tokens (Pivot-local or non-utility classNames)')
    print(' '.join(missing[:80]))

if __name__ == '__main__':
    main()
