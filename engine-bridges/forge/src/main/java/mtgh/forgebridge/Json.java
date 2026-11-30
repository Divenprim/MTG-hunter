// SPDX-License-Identifier: GPL-3.0-or-later
package mtgh.forgebridge;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Minimal dependency-free JSON codec for the bridge protocol. */
final class Json {
    private final String source;
    private int offset;

    private Json(String source) { this.source = source; }

    static Object parse(String source) {
        Json parser = new Json(source);
        Object value = parser.value();
        parser.space();
        if (parser.offset != source.length()) throw parser.error("trailing input");
        return value;
    }

    static String stringify(Object value) {
        StringBuilder out = new StringBuilder();
        write(out, value);
        return out.toString();
    }

    private Object value() {
        space();
        if (offset >= source.length()) throw error("unexpected end of input");
        char c = source.charAt(offset);
        if (c == '{') return object();
        if (c == '[') return array();
        if (c == '"') return string();
        if (c == 't') { literal("true"); return Boolean.TRUE; }
        if (c == 'f') { literal("false"); return Boolean.FALSE; }
        if (c == 'n') { literal("null"); return null; }
        if (c == '-' || Character.isDigit(c)) return number();
        throw error("unexpected character '" + c + "'");
    }

    private Map<String, Object> object() {
        offset++;
        Map<String, Object> result = new LinkedHashMap<>();
        space();
        if (take('}')) return result;
        while (true) {
            space();
            if (offset >= source.length() || source.charAt(offset) != '"') throw error("object key expected");
            String key = string();
            space();
            expect(':');
            result.put(key, value());
            space();
            if (take('}')) return result;
            expect(',');
        }
    }

    private List<Object> array() {
        offset++;
        List<Object> result = new ArrayList<>();
        space();
        if (take(']')) return result;
        while (true) {
            result.add(value());
            space();
            if (take(']')) return result;
            expect(',');
        }
    }

    private String string() {
        expect('"');
        StringBuilder out = new StringBuilder();
        while (offset < source.length()) {
            char c = source.charAt(offset++);
            if (c == '"') return out.toString();
            if (c != '\\') { out.append(c); continue; }
            if (offset >= source.length()) throw error("unfinished escape");
            char e = source.charAt(offset++);
            switch (e) {
                case '"': case '\\': case '/': out.append(e); break;
                case 'b': out.append('\b'); break;
                case 'f': out.append('\f'); break;
                case 'n': out.append('\n'); break;
                case 'r': out.append('\r'); break;
                case 't': out.append('\t'); break;
                case 'u':
                    if (offset + 4 > source.length()) throw error("unfinished unicode escape");
                    try { out.append((char) Integer.parseInt(source.substring(offset, offset + 4), 16)); }
                    catch (NumberFormatException ex) { throw error("invalid unicode escape"); }
                    offset += 4;
                    break;
                default: throw error("invalid escape");
            }
        }
        throw error("unterminated string");
    }

    private Number number() {
        int start = offset;
        if (take('-')) { /* sign */ }
        while (offset < source.length() && Character.isDigit(source.charAt(offset))) offset++;
        boolean decimal = false;
        if (take('.')) {
            decimal = true;
            while (offset < source.length() && Character.isDigit(source.charAt(offset))) offset++;
        }
        if (offset < source.length() && (source.charAt(offset) == 'e' || source.charAt(offset) == 'E')) {
            decimal = true; offset++;
            if (offset < source.length() && (source.charAt(offset) == '+' || source.charAt(offset) == '-')) offset++;
            while (offset < source.length() && Character.isDigit(source.charAt(offset))) offset++;
        }
        String raw = source.substring(start, offset);
        try { return decimal ? Double.valueOf(raw) : Long.valueOf(raw); }
        catch (NumberFormatException ex) { throw error("invalid number"); }
    }

    private void literal(String expected) {
        if (!source.startsWith(expected, offset)) throw error("expected " + expected);
        offset += expected.length();
    }

    private void space() {
        while (offset < source.length() && Character.isWhitespace(source.charAt(offset))) offset++;
    }

    private boolean take(char expected) {
        if (offset < source.length() && source.charAt(offset) == expected) { offset++; return true; }
        return false;
    }

    private void expect(char expected) {
        if (!take(expected)) throw error("expected '" + expected + "'");
    }

    private IllegalArgumentException error(String message) {
        return new IllegalArgumentException(message + " at offset " + offset);
    }

    @SuppressWarnings("unchecked")
    private static void write(StringBuilder out, Object value) {
        if (value == null) { out.append("null"); return; }
        if (value instanceof String) { quote(out, (String) value); return; }
        if (value instanceof Number || value instanceof Boolean) { out.append(value); return; }
        if (value instanceof Map) {
            out.append('{'); boolean comma = false;
            for (Map.Entry<Object, Object> entry : ((Map<Object, Object>) value).entrySet()) {
                if (comma) out.append(','); comma = true;
                quote(out, String.valueOf(entry.getKey())); out.append(':'); write(out, entry.getValue());
            }
            out.append('}'); return;
        }
        if (value instanceof Iterable) {
            out.append('['); boolean comma = false;
            for (Object item : (Iterable<?>) value) { if (comma) out.append(','); comma = true; write(out, item); }
            out.append(']'); return;
        }
        throw new IllegalArgumentException("cannot encode " + value.getClass());
    }

    private static void quote(StringBuilder out, String value) {
        out.append('"');
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            switch (c) {
                case '"': out.append("\\\""); break;
                case '\\': out.append("\\\\"); break;
                case '\b': out.append("\\b"); break;
                case '\f': out.append("\\f"); break;
                case '\n': out.append("\\n"); break;
                case '\r': out.append("\\r"); break;
                case '\t': out.append("\\t"); break;
                default:
                    if (c < 0x20) out.append(String.format("\\u%04x", (int) c)); else out.append(c);
            }
        }
        out.append('"');
    }
}
