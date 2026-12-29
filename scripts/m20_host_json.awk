# Read one canonical, compact B3D JSON record with POSIX awk. Only compare
# simple ASCII values. Preserve any escapes, never execute keys or values.
function token(    t) {
    if (!match(src, /^("(\\.|[^"\\])*"|[0-9eE+.-]+|true|false|null|[][{}:,])/)) exit 2
    t = substr(src, 1, RLENGTH)
    src = substr(src, RLENGTH + 1)
    return t
}
function value(p, t,    open, closec, n, k, field) {
    if (t != "{" && t != "[") {
        if (t ~ /^[]}:,]$/) exit 2
        values[p] = substr(t,1,1) == "\"" ? substr(t,2,length(t)-2) : t
        return
    }
    open = t
    closec = open == "{" ? "}" : "]"
    n = 0
    t = token()
    if (t != closec) {
        while (1) {
            if (open == "{") {
                if (substr(t,1,1) != "\"" || token() != ":") exit 2
                k = substr(t,2,length(t)-2)
                t = token()
            } else k = n
            field = p == "" ? k : p "." k
            value(field, t)
            n++
            t = token()
            if (t == closec) break
            if (t != ",") exit 2
            t = token()
        }
    }
    values[p ".#"] = n
}
{
    if (NR != 1) exit 2
    sub(/\r$/, "")
    src = $0
    value("", token())
    if (length(src)) exit 2
    if (files) {
        if (!values["files.#"]) exit 2
        for (i=0; i<values["files.#"]; i++) {
            name = values["files." i ".path"]
            sha = values["files." i ".sha256"]
            if (name !~ /^[a-zA-Z0-9_][-a-zA-Z0-9_./]*$/ || name ~ /\.\./ ||
                length(sha) != 64 || sha !~ /^[a-f0-9]+$/) exit 2
            print sha "  " name
        }
        next
    }
    if (list != "") {
        count = 0
        for (i=0; i<values[list ".#"]; i++) {
            name = list "." i "."
            if (values[name key] == wanted) { count++; target = name path }
        }
        if (count != 1) exit 2
    } else target = path
    if (!(target in values)) exit 2
    print values[target]
}
END { if (!NR) exit 2 }
