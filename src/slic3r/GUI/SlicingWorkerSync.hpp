#ifndef SLIC3R_GUI_SLICING_WORKER_SYNC_HPP
#define SLIC3R_GUI_SLICING_WORKER_SYNC_HPP

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <exception>
#include <mutex>

namespace Slic3r::SlicingWorkerSync {

// Never equate a diagnostic timeout with completed cancellation. The caller
// owns the mutex and must retain resources until the worker acknowledges stop.
template<class Rep, class Period, class Pred, class Warn>
void wait_until_stopped(std::condition_variable& condition,
                        std::unique_lock<std::mutex>& lock,
                        std::chrono::duration<Rep, Period> interval,
                        Pred stopped, Warn warn)
{
    while (!condition.wait_for(lock, interval, stopped)) {
        // Diagnostics must not break the ownership barrier.
        try { warn(); } catch (...) {}
    }
}

// Read a consistent terminal snapshot under the caller's existing mutex.
template<class State, class Predicate>
State wait_for_state(std::condition_variable& condition,
                     std::unique_lock<std::mutex>& lock,
                     const std::atomic<State>& published_state,
                     Predicate ready)
{
    State observed = published_state.load();
    condition.wait(lock, [&] {
        observed = published_state.load();
        return ready(observed);
    });
    return observed;
}

// Shared by the worker and queued UI callback. The callback must own its
// captures, as reentrant UI cancellation may let the worker return first.
class UITask {
public:
    template<class Task>
    void run(const Task& task)
    {
        {
            std::lock_guard<std::mutex> lock(m_mutex);
            if (m_state != State::Planned)
                return;
            m_state = State::Running;
        }
        std::exception_ptr error;
        try { task(); } catch (...) { error = std::current_exception(); }
        {
            std::lock_guard<std::mutex> lock(m_mutex);
            if (m_state == State::Running) {
                m_error = error;
                m_state = State::Finished;
            }
        }
        m_condition.notify_all();
    }

    void cancel()
    {
        {
            std::lock_guard<std::mutex> lock(m_mutex);
            if (m_state == State::Planned || m_state == State::Running)
                m_state = State::Canceled;
        }
        m_condition.notify_all();
    }

    bool wait()
    {
        std::unique_lock<std::mutex> lock(m_mutex);
        m_condition.wait(lock, [this] {
            return m_state == State::Finished || m_state == State::Canceled;
        });
        if (m_state == State::Canceled)
            return false;
        if (m_error)
            std::rethrow_exception(m_error);
        return true;
    }

private:
    enum class State { Planned, Running, Finished, Canceled };
    State m_state = State::Planned;
    std::mutex m_mutex;
    std::condition_variable m_condition;
    std::exception_ptr m_error;
};

} // namespace Slic3r::SlicingWorkerSync
#endif
