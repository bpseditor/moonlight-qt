/*
Run from the repository root:
g++ -std=c++17 -fPIC scripts/tests/ping-pacer.cpp -Iapp \
  -Imoonlight-common-c/moonlight-common-c/src \
  $(pkg-config --cflags --libs Qt6Core Qt6Gui Qt6Qml sdl2 SDL2_ttf libavcodec libavutil) \
  -o /tmp/test-ping-pacer && /tmp/test-ping-pacer
*/
#include "streaming/video/ffmpeg-renderers/renderer.h"
#include <QQueue>
#include <QMutex>
#include <QWaitCondition>
#define private public
#include "streaming/video/ffmpeg-renderers/pacer/pacer.h"
#undef private
#include "streaming/video/ffmpeg-renderers/pacer/pacer.cpp"
#include <cassert>

static uint64_t clockUs = 100000;
static uint32_t measuredRtt = 0, measuredVariance = 0;
static bool measurementAvailable = false;
bool LiGetEstimatedRttInfo(uint32_t* rtt, uint32_t* variance) {
    *rtt = measuredRtt;
    *variance = measuredVariance;
    return measurementAvailable;
}
uint64_t LiGetMicroseconds() { return clockUs; }
int StreamUtils::getDisplayRefreshRate(SDL_Window*) { return 60; }

class Renderer : public IFFmpegRenderer {
public:
    Renderer() : IFFmpegRenderer(RendererType::Unknown) {}
    bool initialize(PDECODER_PARAMETERS) override { return true; }
    bool prepareDecoderContext(AVCodecContext*, AVDictionary**) override { return true; }
    void renderFrame(AVFrame*) override {}
    bool isRenderThreadSupported() override { return false; }
};
int main() {
    Renderer renderer;
    VIDEO_STATS stats = {};
    // Exercise the actual sampler and budget policy with controlled RTT.
    const int cases[][4] = {
        {60, 0, 0, 0}, {60, 1, 0, 49}, {60, 60, 0, 20},
        {60, 100, 0, 17}, {120, 100, 0, 9}, {30, 100, 0, 34},
        {480, 2000, 0, 3}, {60, 60, 1000, 37}, {480, 1, 0, 9}
    };
    for (const auto& entry : cases) {
        Pacer candidate(&renderer, &stats);
        assert(candidate.initialize(nullptr, entry[0], false));
        measuredRtt = entry[1];
        measuredVariance = entry[2];
        measurementAvailable = true;
        candidate.updateNetworkLatencyBudget();
        assert(candidate.m_QueueBudgetUs == (uint64_t)entry[3] * 1000);
    }
    Pacer pacer(&renderer, &stats);
    assert(pacer.initialize(nullptr, 60, false));
    measurementAvailable = false;
    pacer.updateNetworkLatencyBudget();
    assert(pacer.m_QueueBudgetUs == 0);
    measurementAvailable = true;
    measuredRtt = 100;
    measuredVariance = 0;
    pacer.updateNetworkLatencyBudget(); // Sample no more than once a second.
    assert(pacer.m_QueueBudgetUs == 0);
    clockUs += 1000000;
    pacer.updateNetworkLatencyBudget();
    assert(pacer.m_QueueBudgetUs == 17000);
    measuredRtt = 20;
    clockUs += 1000000;
    pacer.updateNetworkLatencyBudget();
    assert(pacer.m_SmoothedRttMs == 80); // Smooth rather than jump to 20.
    measurementAvailable = false;
    clockUs += 1000000;
    pacer.updateNetworkLatencyBudget();
    assert(pacer.m_QueueBudgetUs == 0 && pacer.m_SmoothedRttMs == 0);
    measurementAvailable = true;
    clockUs += 1000000;
    pacer.updateNetworkLatencyBudget();
    assert(pacer.m_QueueBudgetUs == 40000); // Recover using a fresh sample.

    clockUs = 100000;
    pacer.m_QueueBudgetUs = 0;
    QQueue<AVFrame*> frames;
    auto add = [&](int64_t timestamp) {
        auto frame = av_frame_alloc();
        frame->pkt_dts = timestamp;
        frames.enqueue(frame);
    };
    add(1000); add(90000);
    pacer.dropStaleFrames(frames); // No measurement: preserve existing queue.
    assert(frames.size() == 2 && stats.pacerDroppedFrames == 0);
    pacer.m_QueueBudgetUs = 17000;
    pacer.dropStaleFrames(frames);
    assert(frames.size() == 1 && frames.head()->pkt_dts == 90000);
    assert(stats.pacerDroppedFrames == 1);
    clockUs += 100000;
    pacer.dropStaleFrames(frames); // Never discard the only frame.
    assert(frames.size() == 1);
    add(clockUs); add(clockUs);
    pacer.dropStaleFrames(frames);
    assert(frames.size() == 2 && stats.pacerDroppedFrames == 2);
    while (!frames.isEmpty()) { auto frame = frames.dequeue(); av_frame_free(&frame); }
}
