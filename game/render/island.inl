// 靜態微縮場景。以世界座標建模，所有色票均為 sRGB，分組供 ID 平面查詢。
struct BeaconIsland {
    Builder& b;
    static constexpr Vec Z{0,0,1};
    static constexpr unsigned navy=0x203850, cream=0xfff4d7, red=0xef4530, gold=0xffbd44;
    static constexpr double tau=2*std::numbers::pi;
    unsigned seed=478;
    double random() {
        seed=1664525u*seed+1013904223u;
        return (seed>>8)/16777216.;
    }
    static Vec radial(double a) {return {std::cos(a),std::sin(a),0};}
    static unsigned shade(unsigned rgb,double scale) {
        auto channel=[&](int shift){return unsigned(((rgb>>shift)&255)*scale)<<shift;};
        return channel(16)|channel(8)|channel(0);
    }
    void tri(Vec a,Vec c,Vec d,unsigned rgb) {
        // 保留模型各面微弱明暗差，使 unlit 也能讀出造型。
        const auto n=unit(cross(c-a,d-a));
        b.triangle(a,c,d,shade(rgb,0.82+0.18*std::max(0.,dot(n,Vec{-.51,-.49,.70}))));
    }
    void quad(Vec a,Vec c,Vec d,Vec e,unsigned rgb) {
        tri(a,c,d,rgb); tri(a,d,e,rgb);
    }
    void box(Vec p,double w,double d,double h,unsigned rgb,double yaw=0) {
        Vec x=radial(yaw)*(w/2),y=cross(Z,radial(yaw))*(d/2),z=Z*(h/2);
        auto face=[&](Vec o,Vec u,Vec v){quad(o-u-v,o+u-v,o+u+v,o-u+v,rgb);};
        face(p+z,x,y); face(p-z,y,x); face(p+x,y,z); face(p-x,z,y);
        face(p+y,z,x); face(p-y,x,z);
    }
    // 沿軸線生成截錐。相鄰開口接合時省略內面。
    void rod(Vec p,Vec q,double r,double t,unsigned rgb,int sides=8,bool caps=true) {
        Vec axis=unit(q-p);
        Vec x=std::abs(axis.z)>.99 ? unit(cross(Vec{0,1,0},axis)):unit(cross(Z,axis));
        Vec y=cross(axis,x);
        auto ring=[&](int i){double a=tau*(i%sides)/sides; return x*std::cos(a)+y*std::sin(a);};
        for(int i=0;i<sides;++i) {
            Vec u=ring(i),v=ring(i+1);
            if(t>0) quad(p+u*r,p+v*r,q+v*t,q+u*t,rgb);
            else tri(p+u*r,p+v*r,q,rgb);
            if(caps) {
                tri(p,p+v*r,p+u*r,rgb);
                if(t>0) tri(q,q+u*t,q+v*t,rgb);
            }
        }
    }
    void water() {
        b.group("sea");
        rod({0,0,-.91},{0,0,-.76},7.42,7.6,navy,80);
        rod({0,0,-.76},{0,0,-.58},7.6,7.6,0x116288,80,false);
        rod({0,0,-.58},{0,0,0},7.6,7.6,0x1185ab,80,false);
        // 礁岸外緣的淺灘逐漸轉入深海。
        const unsigned colors[]={0x6be2d0,0x48d7cd,0x29c6c8,0x18b6c9,0x10a5c1,0x1199ba};
        Vec prev{0,0,0};
        for(int i=0;i<80;++i) {
            auto edge=[](int k,int j) {
                double a=tau*(k%80)/80;
                double s=(5-j)/5.;
                return radial(a)*(7.6-s*(2.95+.48*std::cos(2*a)+.11*std::sin(9*a)))+Vec{0,.28*s,0};
            };
            tri(prev,edge(i,0),edge(i+1,0),colors[0]);
            for(int j=1;j<=5;++j)
                quad(edge(i,j-1),edge(i,j),edge(i+1,j),edge(i+1,j-1),colors[j]);
        }
        b.group("ripples");
        for(int i=0;i<185;++i) {
            Vec p=radial(tau*random())*(4+random()*3.15)+Z*.015;
            Vec x=Vec{.93,.37,0}*(.05+.34*random()),y=Vec{-.37,.93,0}*(.018+.055*random());
            quad(p-x,p-y,p+x,p+y,i%5==0?0xf2ffff:0x83e9e7);
        }
    }
    void rocks() {
        b.group("cliffs");
        constexpr int n=29;
        Vec shore[n],rim[n],lawn[n];
        for(int i=0;i<n;++i) {
            Vec v=radial(tau*i/n);
            Vec radius{4.38*v.x,3.32*v.y,0};
            shore[i]=Vec{0,.26,-.03}+radius*(.94+.12*random());
            rim[i]=Vec{0,.26,1.37}+radius*(.86+.11*random());
            lawn[i]=Vec{0,.26,1.54}+radius*(.81+.08*random());
        }
        for(int i=0;i<n;++i) {
            int k=(i+1)%n;
            tri(shore[i],shore[k],rim[k],i%2?0x59617a:0x717079);
            tri(shore[i],rim[k],rim[i],i%3?0x8c8383:0xac9886);
            quad(rim[i],rim[k],lawn[k],lawn[i],0x93b956);
            tri(lawn[i],lawn[k],{0,.26,1.54},0xc5d75e);
        }
        b.group("reefs");
        const unsigned basalt[]={0x4b566f,0x696c80,0x84828b,0x968682};
        for(int i=0;i<52;++i) {
            Vec v=radial(tau*i/52);
            Vec p{4.4*v.x,.26+3.35*v.y,0};
            if(i%3==0) p=p*(1+.32*random());
            if(p.y<0 && std::abs(p.x-.41)<.96) continue;
            double r=.17+.47*random(),h=.23+1.53*r*random();
            rod(p-Z*.02,p+v*(r*.18)+Z*h,r,r*.64,basalt[i%4],5);
            rod(p+Z*.023,p+Z*.027,r*1.31,r*1.29,0xc5fff1,7);
        }
        b.group("lawn");
        for(int i=0;i<60;++i) {
            Vec d=radial(tau*random());
            Vec p{3.37*d.x,.26+2.55*d.y,1.545};
            rod(p,p+Z*.004,.09+.27*random(),.14,i%2?0xe4e979:0x9bc54b,5);
        }
    }
    void tower() {
        b.group("tower");
        Vec o{-1.33,.68,0};
        auto band=[&](double z,double h,double r,double t,unsigned c){
            rod(o+Z*z,o+Z*(z+h),r,t,c,24);
        };
        band(1.55,.18,1.67,1.60,0x8ba141);
        band(1.73,.38,1.49,1.46,0xdac4a3);
        band(2.11,.14,1.49,1.46,navy);
        band(2.25,1.39,1.24,1.11,cream);
        band(3.64,1.09,1.11,1.01,red);
        band(4.73,1.09,1.01,.91,cream);
        band(5.82,.93,.91,.82,red);
        band(6.75,.39,.82,.79,cream);
        band(7.14,.21,.81,1.18,navy);
        band(7.35,.10,1.18,1.18,cream);
        for(int i=0;i<4;++i) {
            double z=i==0?2.82:3.13+i*1.06,a=i==0?.14:.42;
            Vec p=o+radial(a-tau/4)*(1.24-.094*(z-2.25))+Z*z;
            box(p,i==0?.57:.34,.16,i==0?1.16:.57,navy,a);
            box(p+radial(a-tau/4)*.091,i==0?.43:.21,.04,i==0?1.02:.42,i==0?0x146a75:0xffcb65,a);
            if(i>0) box(p+radial(a-tau/4)*.14,.23,.05,.05,navy,a);
        }
        b.group("lantern");
        band(7.45,.24,.68,.68,red);
        band(7.69,.11,.73,.73,navy);
        band(7.80,.90,.59,.59,0xffe383);
        band(8.70,.11,.85,.85,navy);
        band(8.81,.56,.84,.10,red);
        band(9.37,.32,.05,.05,navy);
        band(9.69,.10,.10,.07,gold);
        for(int i=0;i<16;++i) {
            Vec u=radial(tau*i/16),v=radial(tau*(i+1)/16);
            Vec p=o+u*1.12+Z*7.45;
            rod(p,p+Z*.49,.027,.027,navy,4,false);
            rod(p+Z*.48,o+v*1.12+Z*7.93,.034,.034,navy,5,false);
            if(i%2==0) rod(o+u*.61+Z*7.79,o+u*.61+Z*8.71,.047,.047,navy,6,false);
        }
    }
    void cottage() {
        b.group("cottage");
        Vec p{1.76,.26,1.57};
        box(p+Z*.12,2.10,1.94,.28,0x817b77);
        box(p+Z*.83,2,1.83,1.2,0xffc358);
        for(int side:{-1,1}) {
            Vec x{1.*side,0,0},y{0,1.*side,0};
            Vec gable=p+y*.915+Z*1.43;
            tri(gable+x,gable-x,gable+Z*.77,cream);
            Vec peak=p+Z*2.24,edge=p+x*1.2+Z*1.34;
            y=y*1.12;
            quad(peak-y,edge-y,edge+y,peak+y,red);
            quad(edge-y,edge-y-Z*.11,edge+y-Z*.11,edge+y,0x9d342a);
            for(int s:{-1,1}) rod(peak+y*s,edge+y*s,.065,.065,cream,5);
            for(double offset:{-.42,.42}) {
                Vec frame=p+x*1.01+Vec{0,offset,.87};
                box(frame,.08,.50,.58,cream);
                box(frame+x*.05,.04,.36,.45,navy);
                box(frame+x*.08,.04,.04,.44,cream);
            }
        }
        rod(p+Vec{0,-1.16,2.24},p+Vec{0,1.16,2.24},.077,.077,0xff7852,6);
        box(p+Vec{-.12,-.932,.72},.6,.08,.99,0x116378);
        box(p+Vec{-.12,-.97,1.27},.76,.19,.12,cream);
        box(p+Vec{0,-.96,1.72},.33,.07,.33,navy);
        box(p+Vec{.62,.54,2.07},.35,.34,.92,0xbb5440);
        box(p+Vec{.62,.54,2.52},.46,.44,.14,cream);
        b.group("pines");
        auto pine=[&](double x,double y,double h) {
            Vec q{x,y,1.54};
            rod(q,q+Z*.015,.59,.52,0x82ad44,8);
            rod(q,q+Z*(h*.43),.1,.08,0x6e4741,6);
            rod(q+Z*(h*.19),q+Z*(h*.76),h*.24,0,0x106961,8);
            rod(q+Z*(h*.41),q+Z*(h*.89),h*.19,0,0x138472,8);
            rod(q+Z*(h*.62),q+Z*h,h*.15,0,0x39ac76,8);
        };
        pine(-3,.35,1.82); pine(-2.84,-.48,1.32); pine(-2.53,1.73,2.41);
        pine(.77,2.10,2.62); pine(1.59,2.14,1.92); pine(2.89,1.48,2.56);
        pine(3.23,.61,1.73); pine(3.04,-.16,1.25);
    }
    void pier() {
        b.group("path");
        for(int i=0;i<8;++i) {
            Vec p{.48+(i-3)*.16,-2.09+i*.19,1.57};
            box(p,.72,.25,.05,0xf4d394,.40);
        }
        for(int i=0;i<6;++i) box({-.18-.17*i,-1.53+.15*i,1.57},.65,.25,.06,0xf4d394,-.56);
        b.group("pier");
        for(int i=0;i<22;++i) {
            double y=-2.12-.181*i,z=std::max(.48,1.61-.123*std::max(0,i-5));
            box({.35,y,z},1.19,.17,.135,i%2?0xc88753:0xe9a661);
            if(i%4==1) for(double x:{-.25,.95}) {
                Vec p{x,y,z};
                rod({x,y,0},p+Z*.32,.09,.085,0x704a38,7);
                rod(p+Z*.26,p+Z*.33,.095,.095,cream,7);
            }
        }
        for(int side:{-1,1}) {
            Vec p{.35+.59*side,-3.025,2.08},q{p.x,-4.65,.93};
            rod(p,q,.054,.054,0x935630,6);
            rod(p-Z*.48,p,.065,.065,0x935630,6);
            rod(q-Z*.45,q,.065,.065,0x935630,6);
        }
    }
    void sailboat() {
        b.group("boat");
        Vec p{4.07,-4.26,.36};
        Vec x=radial(-.06),y=cross(Z,x);
        rod(p-Z*.32,p-Z*.31,.84,.79,0x11899d,12);
        for(int i=0;i<14;++i) {
            auto hull=[&](int j){double a=tau*j/14;return x*(1.16*std::cos(a))+y*(.46*std::sin(a));};
            Vec a=hull(i),c=hull(i+1);
            quad(p+a*.7-Z*.37,p+c*.7-Z*.37,p+c-Z*.08,p+a-Z*.08,red);
            quad(p+a-Z*.08,p+c-Z*.08,p+c,p+a,cream);
            tri(p,p+a,p+c,0xffc88e);
        }
        rod(p,p+Z*2.33,.047,.037,navy,7);
        Vec low=p+Z*.24;
        tri(low,low+x*1.01,p+Z*2.16,cream);
        tri(low,low+Z*1.64,low-x*.93,0xffad38);
        tri(p+Z*2.1,p+x*.64+Z*2.23,p+Z*2.36,red);
    }
    void gulls() {
        b.group("gulls");
        auto gull=[&](Vec p,double scale,double yaw) {
            Vec x=radial(yaw)*scale,y=cross(Z,x);
            for(double s:{-1.,1.}) {
                Vec mid=p+x*(s*.45)+Z*(scale*.29);
                Vec tip=p+x*s+Z*(scale*.13);
                Vec back=mid+y*.09,front=mid-y*.15;
                rod(p,p+x*(s*.45)+Z*(scale*.29),.08,.054,cream,5);
                rod(mid,tip,.067,.01,navy,5);
                if(s>0) {quad(p-y*.07,front,back,p+y*.08,cream);tri(front,tip,back,cream);}
                else {quad(p+y*.08,back,front,p-y*.07,cream);tri(back,tip,front,cream);}
            }
        };
        gull({2.39,2.1,6.59},.75,.14);
        gull({3.89,1.73,5.94},.52,.68);
        gull({-4.43,.32,4.87},.60,.11);
    }
};

void island(Builder& b) {
    BeaconIsland scene{b};
    scene.water();
    scene.rocks();
    scene.tower();
    scene.cottage();
    scene.pier();
    scene.sailboat();
    scene.gulls();
}

