"""Context-sensitive completion for markup, stylesheets and data files."""
import re

from extensions.api import CompletionItem

TAGS = """html head title body base link meta style script noscript header footer main nav aside section article div span p a img picture source video audio canvas svg path
h1 h2 h3 h4 h5 h6 strong em b i small pre code blockquote br hr ul ol li dl dt dd table thead tbody tr th td tfoot caption form label input textarea select option button
fieldset legend datalist details summary dialog template slot iframe progress figure figcaption time address output aside mark""".split()
ATTRIBUTES = "id class style title name href src alt for type value placeholder width height role target rel action method required disabled checked selected readonly autofocus tabindex loading aria-label aria-hidden data-testid".split()
JSX_ATTRS = "className htmlFor style id key ref onClick onChange onSubmit onKeyDown onFocus onBlur onInput disabled href src alt type value name placeholder children role aria-label data-testid".split()
CSS_PROPERTIES = """align-items align-content align-self animation appearance aspect-ratio background background-color background-image background-position background-repeat background-size
border border-color border-radius border-bottom border-top border-width border-style box-sizing box-shadow bottom color content cursor display flex flex-basis flex-direction flex-grow flex-wrap
font font-family font-size font-style font-weight gap grid grid-area grid-column grid-row grid-template-columns grid-template-rows height inset justify-content left letter-spacing line-height
margin margin-top margin-bottom margin-right margin-left max-width max-height min-width min-height object-fit opacity outline overflow overflow-x overflow-y padding padding-top padding-bottom
padding-left padding-right pointer-events position right text-align text-decoration text-overflow text-transform top transform transition user-select vertical-align visibility white-space
width word-break z-index""".split()
CSS_VALUES = {
    "display": "none block inline inline-block flex inline-flex grid inline-grid contents table",
    "position": "static relative absolute fixed sticky", "flex-direction": "row column row-reverse column-reverse",
    "flex-wrap": "wrap nowrap wrap-reverse", "box-sizing": "border-box content-box",
    "cursor": "pointer default text grab grabbing wait move not-allowed",
    "font-weight": "normal bold bolder lighter", "text-align": "left center right justify start end",
    "overflow": "hidden auto scroll visible clip", "visibility": "visible hidden collapse",
    "white-space": "normal nowrap pre pre-wrap pre-line", "object-fit": "contain cover fill none scale-down",
}


def mode_for(language, base):
    if language in {"html", "xml", "tsx", "jsx"}:
        if re.search(r"</$", base):
            return "close"
        if base.endswith("<"):
            return "tag"
        if re.search(r"<[\w:.-]+(?:\s[^<>]*)?\s$", base):
            return "attribute"
        if language in {"html", "xml"}:
            return "markup"
    if language == "css":
        if re.search(r"[\w-]+\s*:\s*[^;{}]*$", base):
            return "css-value"
        return "css-key"
    if language == "json":
        if re.search(r'(?:^|[{,])\s*"$', base):
            return "quoted-key"
        return "json-value"
    if language == "yaml":
        return "yaml-value" if re.search(r":\s+[^:]*$", base) else "yaml-key"
    if language == "md":
        return "fence" if re.search(r"(?:\x60{3}|~~~)\s*$", base) else "markdown"
    return ""


def markup_items(ctx, language, symbols):
    mode = ctx.mode
    rest = ctx.rest.lstrip()
    if mode in {"tag", "close", "markup"}:
        if mode == "markup" and ctx.before.strip():
            return
        tags = set(symbols.tags)
        if language == "xml":
            tags.update("xml root item name value description version project groupId artifactId dependency dependencies configuration property".split())
        else:
            tags.update(TAGS)
        if language in {"tsx", "jsx"}:
            tags.update(name for name in symbols.kinds if name[:1].isupper())
        for tag in tags:
            suffix = ">" if mode == "close" and not rest.startswith(">") else ""
            yield CompletionItem(tag, "tag", insert_text=tag + suffix if suffix else "")
    elif mode == "attribute":
        defaults = JSX_ATTRS if language in {"tsx", "jsx"} else ATTRIBUTES
        if language == "xml":
            defaults = ["id", "name", "value", "type", "xmlns", "version", "encoding", "xml:lang"]
        for name in symbols.attributes.union(defaults):
            text = "" if rest.startswith("=") else name + '=""'
            yield CompletionItem(name, "attribute", insert_text=text)
    elif mode == "css-key":
        for name in symbols.keys.union(CSS_PROPERTIES):
            yield CompletionItem(name, "property", insert_text="" if rest.startswith(":") else name + ": ")
    elif mode == "css-value":
        prop = re.split(r"[;{]", ctx.before.rsplit(":", 1)[0])[-1].strip()
        defaults = "auto none normal"
        if prop.startswith(("justify-", "align-")):
            defaults = "center start end flex-start flex-end stretch space-between space-around space-evenly baseline"
        elif prop.startswith(("color", "background")) or prop.endswith("-color"):
            defaults = "transparent currentColor black white red blue green"
        for name in (CSS_VALUES.get(prop, defaults) + " inherit initial unset revert").split():
            yield CompletionItem(name, "value")
        for name in symbols.keys:
            yield CompletionItem(name, "variable")
        for name in "var calc min max clamp rgb rgba hsl".split():
            yield CompletionItem(name, "function")
    elif mode in {"yaml-key", "quoted-key"}:
        for name in symbols.keys:
            suffix = ": " if mode == "yaml-key" and not rest.startswith(":") else ""
            yield CompletionItem(name, "property", insert_text=name + suffix if suffix else "")
    elif mode in {"json-value", "yaml-value"}:
        for name in ("true", "false", "null"):
            yield CompletionItem(name, "keyword")
    elif mode == "fence":
        from core.language_services import LanguageProviderFactory
        for name in set(LanguageProviderFactory.get_supported_extensions()).union(
                {"python", "javascript", "typescript", "rust", "kotlin", "ruby", "shell", "csharp", "markdown"}):
            yield CompletionItem(name, "builtin", "Язык")
    elif mode == "markdown":
        for name in symbols.keys:
            yield CompletionItem(name, "property", "Ссылка")
        for label, text in (("link", "[текст](url)"), ("image", "![описание](url)"),
                            ("table", "| A | B |\n| --- | --- |\n|   |   |"), ("task", "- [ ] "),
                            ("code", "\x60\x60\x60\n\n\x60\x60\x60"), ("quote", "> ")):
            yield CompletionItem(label, "snippet", insert_text=text)
