#include "bench_protocol.h"
#include "cJSON.h"
#include "esp_app_desc.h"
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

// Dimensions shared with odom_node's *nominal* values, pending measurements.
static const double radius_m = 0.065, track_m = 0.35;

static bool runtime_is_active(const bench_t *b)
{
    return b != NULL && b->runtime != NULL &&
           b->runtime->mode == CHASSIS_MODE_ACTIVE_CONTROL;
}

static void clear_targets(bench_t *b)
{
    b->left_target = b->right_target = 0;
    b->command_at = -1;
    if (b->runtime != NULL) {
        chassis_runtime_set_cmd(b->runtime, 0.0, 0.0);
    }
}

static void close_session(bench_t *b, const char *state, const char *fault)
{
    clear_targets(b);
    b->session = b->heartbeat = false;
    b->state = state;
    b->fault = fault;
    if (b->runtime != NULL) {
        chassis_runtime_set_session(b->runtime, false, b->last_runtime_us);
    }
}

void bench_init(bench_t *b)
{
    *b = (bench_t){0};
    close_session(b, "disabled", "none");
}

void bench_attach_runtime(bench_t *b, chassis_runtime_t *runtime, int64_t now)
{
    if (b == NULL) {
        return;
    }
    b->runtime = runtime;
    b->last_runtime_us = now;
}

void bench_link_error(bench_t *b)
{
    b->used = 0;
    b->discard = true;
    close_session(b, "fault", "uart_error");
}

void bench_tick(bench_t *b, int64_t now)
{
    if (b->used && !b->discard && now - b->frame_at >= FRAME_US) {
        b->discard = true;
        b->invalid++;
        close_session(b, "fault", "frame_timeout");
    }
    if (b->session && now - b->heartbeat_at >= HEARTBEAT_US) {
        b->timed_out_after = now - b->heartbeat_at;
        close_session(b, "fault", "watchdog_timeout");
    } else if (b->command_at >= 0 && now - b->command_at >= COMMAND_US) {
        b->expired_after = now - b->command_at;
        clear_targets(b);
        b->state = "idle";
    }
    if (b->runtime != NULL) {
        double dt_s = (now > b->last_runtime_us) ? ((double)(now - b->last_runtime_us) / 1000000.0) : 0.0;
        b->last_runtime_us = now;
        chassis_runtime_tick(b->runtime, dt_s, now);
        if (b->runtime->last_out.fault_latched && strcmp(b->state, "stopped") != 0) {
            b->session = b->heartbeat = false;
            b->state = "fault";
            if (b->runtime->last_out.fault == MOTION_FAULT_ESTOP) {
                b->fault = "estop";
            } else if (b->runtime->last_out.fault == MOTION_FAULT_ALARM_LEFT) {
                b->fault = "alarm_left";
            } else if (b->runtime->last_out.fault == MOTION_FAULT_ALARM_RIGHT) {
                b->fault = "alarm_right";
            } else {
                b->fault = "watchdog_timeout";
            }
        }
    }
}

static void send_frame(bench_t *b, const char *line, int len)
{
    if (len <= 0 || len > FRAME_LIMIT || !bench_send(line, len)) {
        b->tx_dropped++;
    }
}

void bench_status(bench_t *b, int64_t now)
{
    char line[FRAME_LIMIT+1];
    int n = 0;
    if (runtime_is_active(b)) {
        const motion_output_t *mo = &b->runtime->last_out;
        n = snprintf(line, sizeof(line),
            "{\"version\":\"0.1\",\"seq\":%" PRIu32 ",\"type\":\"status\",\"payload\":{"
            "\"firmware_version\":\"%s\",\"mode\":\"chassis_active\",\"enabled\":%s,"
            "\"state\":\"%s\",\"fault_code\":\"%s\",\"uptime_ms\":%" PRId64 ","
            "\"feedback_valid\":false,\"left_target_rpm\":%.4f,\"right_target_rpm\":%.4f,"
            "\"left_step_hz\":%" PRIu32 ",\"right_step_hz\":%" PRIu32 ","
            "\"invalid\":%" PRIu32 ",\"oversize\":%" PRIu32 ",\"duplicate\":%" PRIu32 ","
            "\"stale\":%" PRIu32 ",\"previews\":%" PRIu32 ",\"tx_dropped\":%" PRIu32 "}}\n",
            b->tx_seq++, esp_app_get_description()->version,
            mo->driver_enable ? "true" : "false", b->state, b->fault, now/1000,
            b->left_target, b->right_target, mo->left_step_hz, mo->right_step_hz,
            b->invalid, b->oversize, b->duplicates, b->stale, b->previews, b->tx_dropped);
    } else {
        n = snprintf(line, sizeof(line),
            "{\"version\":\"0.1\",\"seq\":%" PRIu32 ",\"type\":\"status\",\"payload\":{"
            "\"firmware_version\":\"%s\",\"mode\":\"bench\",\"enabled\":false,"
            "\"state\":\"%s\",\"fault_code\":\"%s\",\"uptime_ms\":%" PRId64 ","
            "\"feedback_valid\":false,\"left_target_rpm\":%.4f,\"right_target_rpm\":%.4f,"
            "\"invalid\":%" PRIu32 ",\"oversize\":%" PRIu32 ",\"duplicate\":%" PRIu32 ","
            "\"stale\":%" PRIu32 ",\"previews\":%" PRIu32 ",\"tx_dropped\":%" PRIu32 ","
            "\"command_expired_us\":%" PRId64 ",\"timeout_us\":%" PRId64 "}}\n",
            b->tx_seq++, esp_app_get_description()->version, b->state, b->fault, now/1000,
            b->left_target, b->right_target, b->invalid, b->oversize, b->duplicates,
            b->stale, b->previews, b->tx_dropped, b->expired_after, b->timed_out_after);
    }
    send_frame(b, line, n);
}

static void ack(bench_t *b, uint32_t seq, bool ok, const char *reason)
{
    char line[192];
    int n = snprintf(line, sizeof(line),
        "{\"version\":\"0.1\",\"seq\":%" PRIu32 ",\"type\":\"ack\",\"payload\":{"
        "\"ack_seq\":%" PRIu32 ",\"result\":\"%s\",\"reason\":\"%s\"}}\n",
        b->tx_seq++, seq, ok ? "accepted" : "rejected", reason);
    send_frame(b, line, n < (int)sizeof(line) ? n : -1);
}

static const cJSON *field(const cJSON *obj, const char *name)
{
    return cJSON_GetObjectItemCaseSensitive(obj, name);
}

static bool text_is(const cJSON *v, const char *text)
{
    return cJSON_IsString(v) && strcmp(v->valuestring, text) == 0;
}

static bool digit(unsigned char ch)
{
    return ch >= '0' && ch <= '9';
}

// cJSON converts all numbers to double. Check syntax while the lexical form
// is still available. The only numeric field in the envelope is uint32 seq.
static const unsigned char *number_end(const unsigned char *p, bool seq)
{
    if (*p == '-') {
        if (seq) return NULL;
        ++p;
    }
    if (!digit(*p) || (*p == '0' && digit(p[1]))) return NULL;
    while (digit(*p)) ++p;
    if (*p == '.') {
        if (seq || !digit(*++p)) return NULL;
        while (digit(*p)) ++p;
    }
    if (*p == 'e' || *p == 'E') {
        if (seq) return NULL;
        ++p;
        if (*p == '-' || *p == '+') ++p;
        if (!digit(*p)) return NULL;
        while (digit(*p)) ++p;
    }
    return p;
}

// Only two object levels exist in the wire format. Limit nesting before cJSON
// recurses, reject embedded NULs, and check UTF-8 even in ignored strings.
static bool valid_shape(const char *s)
{
    int depth = 0;
    bool quoted = false;
    for (const unsigned char *p = (const unsigned char *)s; *p; ++p) {
        if (*p >= 0x80) {
            if (*p < 0xc2 || *p > 0xf4 || (*p == 0xe0 && p[1] < 0xa0) ||
                (*p == 0xed && p[1] >= 0xa0) || (*p == 0xf0 && p[1] < 0x90) ||
                (*p == 0xf4 && p[1] >= 0x90)) {
                return false;
            }
            int tails = *p < 0xe0 ? 1 : (*p < 0xf0 ? 2 : 3);
            while (tails-- > 0) {
                if ((*++p & 0xc0) != 0x80) return false;
            }
        } else if (*p < 0x20 && (quoted || *p != '\t')) {
            return false;
        } else if (*p == '"') {
            quoted = !quoted;
        } else if (quoted && *p == '\\') {
            if (!p[1] || !strncmp((const char *)p, "\\u0000", 6)) return false;
            ++p;
        } else if (!quoted) {
            if (*p == '[' || *p == ']') return false;
            if (*p == '{' && ++depth > 2) return false;
            if (*p == '}' && --depth < 0) return false;
            if (digit(*p) || *p == '-') {
                const unsigned char *end = number_end(p, depth == 1);
                if (!end) return false;
                p = end - 1;
            }
        }
    }
    return !quoted && depth == 0;
}

static bool nonempty(const cJSON *s)
{
    return cJSON_IsString(s) && s->valuestring[0] != '\0';
}

static bool validate(const cJSON *root)
{
    const cJSON *seq = field(root, "seq"), *type = field(root, "type");
    const cJSON *data = field(root, "payload");
    if (!cJSON_IsObject(root) || cJSON_GetArraySize(root) != 4 ||
        !text_is(field(root, "version"), "0.1") || !cJSON_IsObject(data) ||
        !cJSON_IsNumber(seq) || !(seq->valuedouble >= 0 && seq->valuedouble <= UINT32_MAX) ||
        (uint32_t)seq->valuedouble != seq->valuedouble) return false;

    int count = cJSON_GetArraySize(data);
    if (text_is(type, "hello")) {
        return text_is(field(data, "protocol_version"), "0.1") &&
               (count == 1 || (count == 2 && nonempty(field(data, "firmware_version"))));
    }
    if (text_is(type, "heartbeat")) return count == 0;
    if (text_is(type, "stop")) return count == 1 && nonempty(field(data, "reason"));
    const cJSON *v = field(data, "linear_mps"), *w = field(data, "angular_rps");
    return text_is(type, "cmd_vel") && count == 2 &&
           cJSON_IsNumber(v) && isfinite(v->valuedouble) &&
           cJSON_IsNumber(w) && isfinite(w->valuedouble);
}

static void dispatch(bench_t *b, const cJSON *root, int64_t now)
{
    uint32_t seq = (uint32_t)field(root, "seq")->valuedouble;
    const cJSON *type = field(root, "type"), *data = field(root, "payload");
    // Stop is idempotent and always wins, including before hello or with old seq.
    if (text_is(type, "stop")) {
        if (b->runtime != NULL) {
            chassis_runtime_set_software_estop(b->runtime, true);
        }
        close_session(b, "stopped", "software_stop");
        ack(b, seq, true, "stopped");
        return;
    }
    if (text_is(type, "hello")) {
        close_session(b, "disabled", "none");
        b->session = true;
        b->last_seq = seq;
        b->heartbeat_at = now;
        b->expired_after = 0;
        b->timed_out_after = 0;
        if (b->runtime != NULL) {
            chassis_runtime_set_software_estop(b->runtime, false);
            chassis_runtime_set_cmd(b->runtime, 0.0, 0.0);
            chassis_runtime_clear_fault(b->runtime);
            chassis_runtime_set_session(b->runtime, true, now);
        }
        ack(b, seq, true, "hello_ok");
        return;
    }
    if (!b->session) {
        ack(b, seq, false, "handshake_required");
        return;
    }
    uint32_t delta = seq - b->last_seq;
    if (delta == 0) {
        b->duplicates++;
        ack(b, seq, false, "duplicate_ignored");
        return;
    }
    if (delta >= UINT32_C(0x80000000)) {
        b->stale++;
        ack(b, seq, false, "out_of_order");
        return;
    }
    b->last_seq = seq;
    if (text_is(type, "heartbeat")) {
        b->heartbeat = true;
        b->heartbeat_at = now;
        if (b->runtime != NULL) {
            chassis_runtime_heartbeat(b->runtime, now);
        }
        if (b->command_at < 0) b->state = "idle";
        ack(b, seq, true, "heartbeat_ok");
        return;
    }
    if (!b->heartbeat) {
        ack(b, seq, false, "heartbeat_required");
        return;
    }
    double v = field(data, "linear_mps")->valuedouble;
    double w = field(data, "angular_rps")->valuedouble;
    if (fabs(v) > 0.8 || fabs(w) > 1.5) {
        close_session(b, "fault", "velocity_out_of_bounds");
        ack(b, seq, false, "velocity_out_of_bounds");
        return;
    }
    if (runtime_is_active(b)) {
        motion_twist_to_rpm(&b->runtime->ctrl.cfg, v, w, &b->left_target, &b->right_target);
        chassis_runtime_set_cmd(b->runtime, v, w);
        b->command_at = now;
        b->previews++;
        b->state = "active";
        ack(b, seq, true, "active_cmd");
    } else {
        const double rpm_per_mps = 60.0 / (2.0 * M_PI * radius_m);
        b->left_target = (v - w * track_m / 2) * rpm_per_mps;
        b->right_target = (v + w * track_m / 2) * rpm_per_mps;
        b->command_at = now;
        b->previews++;
        b->state = "preview";
        ack(b, seq, true, "preview_only");
    }
}

void bench_feed(bench_t *b, uint8_t byte, int64_t now)
{
    if (byte != '\n') {
        if (b->discard) return;
        if (!b->used) b->frame_at = now;
        if (b->used == FRAME_LIMIT - 1 || byte == '\0' || byte == '\r') {
            if (b->used == FRAME_LIMIT - 1) b->oversize++;
            else b->invalid++;
            b->discard = true;
            close_session(b, "fault", "bad_frame");
        } else {
            b->line[b->used++] = (char)byte;
        }
        return;
    }
    bench_tick(b, now);
    if (!b->discard) {
        b->line[b->used] = '\0';
        cJSON *root = valid_shape(b->line) ?
            cJSON_ParseWithLengthOpts(b->line, b->used + 1, NULL, true) : NULL;
        if (root && validate(root)) {
            dispatch(b, root, now);
        } else {
            b->invalid++;
            close_session(b, "fault", "bad_frame");
        }
        cJSON_Delete(root);
    }
    b->used = 0;
    b->discard = false;
}
