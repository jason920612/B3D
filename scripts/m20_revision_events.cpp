#include <SDL2/SDL.h>
#include <cstdio>
extern "C" void __real_SDL_RenderPresent(SDL_Renderer*);
extern "C" void __wrap_SDL_RenderPresent(SDL_Renderer* r){
    __real_SDL_RenderPresent(r);
    static int passes=0;
    if(++passes%2!=0) return;
    SDL_Event e{};
    if(passes==2||passes==4||passes==6){
        e.type=SDL_KEYDOWN;
        e.key.keysym.scancode=passes==4?SDL_SCANCODE_F5:SDL_SCANCODE_F9;
        e.key.state=SDL_PRESSED;
        std::fprintf(stderr,"frame=%d\n",passes);
        SDL_PushEvent(&e);
        e.type=SDL_KEYUP;
        e.key.state=SDL_RELEASED;
        SDL_PushEvent(&e);
    }
    if(passes==8){
        e.type=SDL_QUIT;
        SDL_PushEvent(&e);
    }
}
extern "C" void __real_SDL_SetWindowTitle(SDL_Window*, const char*);
extern "C" void __wrap_SDL_SetWindowTitle(SDL_Window* w,const char* t){
    std::fprintf(stderr,"loaded\n");
    __real_SDL_SetWindowTitle(w,t);
}
