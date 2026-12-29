#pragma once
#include "session.hpp"
#include <fstream>
namespace b3d::play {
std::string digest(const J& session);
class Trace {
    std::ofstream out;
    std::ifstream input;
    Tick lines = 0;
public:
    Trace(J& session,const Path& trace,const Path& replay);
    bool advance(J& session,J actions);
    bool eof();
    void finish();
};
J simulate(J& session,Tick budget,const Path& trace,const Path& replay,const Path& root={});
void scheduled_tick(J& session);
}
