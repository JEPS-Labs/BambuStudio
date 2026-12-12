#pragma once

#include <atomic>
#include <mutex>
#include <utility>

namespace Slic3r::GUI {

// The download worker and UI poller share this state. Message and percentage
// are copied together under a lock; cancellation is safe from either thread.
template<class Message>
class DownloadProgressState
{
public:
    struct Snapshot {
        int percent = 0;
        Message message;
    };

    bool active() const noexcept { return m_active.load(std::memory_order_acquire); }
    void stop() noexcept { m_active.store(false, std::memory_order_release); }

    void set_message(Message message)
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_snapshot.message = std::move(message);
    }

    void update(int percent, Message message)
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_snapshot = {percent, std::move(message)};
    }

    Snapshot snapshot() const
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        return m_snapshot;
    }

    // Construct first in the worker. Every exit, including an early return
    // or exception, releases the UI poller even when no HTTP callback ran.
    class FinishGuard
    {
    public:
        explicit FinishGuard(DownloadProgressState &state) noexcept : m_state(state) {}
        ~FinishGuard() { m_state.stop(); }
        FinishGuard(const FinishGuard &) = delete;
        FinishGuard &operator=(const FinishGuard &) = delete;
    private:
        DownloadProgressState &m_state;
    };

private:
    std::atomic<bool> m_active{true};
    mutable std::mutex m_mutex;
    Snapshot m_snapshot;
};

} // namespace Slic3r::GUI
