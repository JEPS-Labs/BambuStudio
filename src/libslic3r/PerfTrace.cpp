#include "PerfTrace.hpp"
#include "libslic3r/Log.hpp"

#include <cstdio>
#include <cstdlib>
#include <string_view>

namespace Slic3r {

namespace {

std::chrono::steady_clock::time_point &perf_epoch()
{
    static std::chrono::steady_clock::time_point epoch = std::chrono::steady_clock::now();
    return epoch;
}

long long ms_since_startup()
{
    return std::chrono::duration_cast<std::chrono::milliseconds>(
               std::chrono::steady_clock::now() - perf_epoch())
        .count();
}

// An opt-in local trace survives failures in the regular (possibly encrypted)
// log sink. Keep this limited to startup stage identifiers: other perf labels
// can include filenames or other user data. Do not mirror their contents.
void trace_startup_stage(long long elapsed, std::string_view label,
                         const char *event, long long cost = -1) noexcept
{
#if defined(__linux__)
    static const bool enabled = [] {
        const char *value = std::getenv("BAMBU_STABILITY_TRACE");
        return value && std::string_view(value) == "1";
    }();
    if (!enabled || label.compare(0, 8, "startup.") != 0)
        return;
    // Discard suffixes such as counters and reject unexpected stage syntax.
    label = label.substr(0, label.find_first_of(" \t\r\n"));
    if (label.size() > 120 ||
        label.find_first_not_of("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-") != std::string_view::npos)
        return;
    if (cost >= 0)
        std::fprintf(stderr, "[bambu-stability] +%lldms %.*s %s %lldms\n",
                     elapsed, static_cast<int>(label.size()), label.data(), event, cost);
    else
        std::fprintf(stderr, "[bambu-stability] +%lldms %.*s %s\n",
                     elapsed, static_cast<int>(label.size()), label.data(), event);
    std::fflush(stderr);
#else
    (void)elapsed;
    (void)label;
    (void)event;
    (void)cost;
#endif
}

} // namespace

void perf_startup_begin(const std::string &label)
{
    perf_epoch() = std::chrono::steady_clock::now();
    trace_startup_stage(0, label, "begin");
    BOOST_LOG_TRIVIAL(info) << "[perf] +0ms " << label << " begin";
    flush_logs();
}

void perf_mark(const std::string &label)
{
    const auto elapsed = ms_since_startup();
    trace_startup_stage(elapsed, label, "mark");
    BOOST_LOG_TRIVIAL(info) << "[perf] +" << elapsed << "ms " << label;
    flush_logs();
}

PerfTimer::PerfTimer(const std::string &name, bool enabled)
    : m_name(name), m_start(std::chrono::steady_clock::now()), m_enabled(enabled)
{
    if (m_enabled) {
        const auto elapsed = ms_since_startup();
        trace_startup_stage(elapsed, m_name, "begin");
        BOOST_LOG_TRIVIAL(info) << "[perf] +" << elapsed << "ms " << m_name << " begin";
    }
}

PerfTimer::~PerfTimer()
{
    if (!m_enabled)
        return;
    const auto cost = std::chrono::duration_cast<std::chrono::milliseconds>(
                          std::chrono::steady_clock::now() - m_start)
                          .count();
    const auto elapsed = ms_since_startup();
    trace_startup_stage(elapsed, m_name, "cost", cost);
    BOOST_LOG_TRIVIAL(info) << "[perf] +" << elapsed << "ms " << m_name << " cost " << cost
                            << " ms";
    flush_logs();
}

} // namespace Slic3r
