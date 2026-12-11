// Small studio lighting rig. Direct lighting, two strip softboxes, a rim and a coloured floor.
export const vertex = `#version 300 es
precision highp float;
layout(location=0) in vec3 pos;
layout(location=1) in vec3 normal;
layout(location=2) in float material;
layout(location=3) in float joint;
uniform mat3 camera;
uniform vec3 motion;
uniform vec2 framing;
uniform bool optics;
out vec3 local, world, N;
flat out int mat;
void main(){
  vec3 p=pos,n=normal;
  float open=motion.z;
  if(joint>=10.){
    float k=joint==11.?1.:joint==13.?-1.:0.;
    float spin=k*(open*.78+motion.x*.35);
    mat2 rot=mat2(cos(spin),sin(spin),-sin(spin),cos(spin));
    p.xy=rot*p.xy;n.xy=rot*n.xy;
    float tilt=k*(open*.21+motion.y*.085);
    mat2 tip=mat2(cos(tilt),sin(tilt),-sin(tilt),cos(tilt));
    p.yz=tip*p.yz;n.yz=tip*n.yz;
    if(joint==12.){p.xy*=1.+.15*open;p.z+=.32*open;}
    else p.z+=open*(joint==10.?-.16:joint==11.?.11:.15);
  }else if(joint==3.)p.z*=1.+.64*open;
  else if(joint==4.){
    float a=.67*open+.37*motion.x;
    mat2 spin=mat2(cos(a),sin(a),-sin(a),cos(a));
    p.xy=spin*p.xy;n.xy=spin*n.xy;
    p.z+=.058*open;
  }else p.z+=joint*.31*open;
  local=pos;world=p;N=n;mat=int(material+.5);
  vec3 v=camera*p;
  if(joint>=10.) v.xy*=1./(1.-.115*v.z);
  gl_Position=vec4(v.x*framing.x,(v.y+framing.y)*framing.x,-v.z*.28,1.);
}`

export const fragment = `#version 300 es
precision highp float;
in vec3 local,world,N;
flat in int mat;
uniform mat3 camera;
uniform vec3 motion;
uniform bool optics;
uniform sampler2D mark;
out vec4 outColor;
const float PI=3.14159265;
float sat(float a){return clamp(a,0.,1.);}
float bell(float x,float w){float q=x/w;return exp(-q*q);}
float band(float x,float w,float blur){return 1.-smoothstep(w,w+blur,abs(x));}
float edge(float x){float aa=max(.0002,fwidth(x)*.65);return 1.-smoothstep(-aa,aa,x);}
float repeatLine(float x,float width){
  float f=max(fwidth(x),.00001);
  return mix(1.-smoothstep(width-f*.55,width+f*.55,abs(fract(x+.5)-.5)),2.*width,smoothstep(.38,1.,f));
}
vec3 lightbox(vec3 r,float rough,vec3 tint){
  float u=r.x+.43*r.y-.2*r.z-.27*motion.x;
  float v=r.y-.22*r.x+.18*motion.y;
  float k=.016+rough;
  float white=.028+.12*sat(r.y+.28)
    +3.1*band(u+.39,.14,k)*band(v-.24,.68,k)
    +4.2*band(u+.13,.021,k)*band(v-.34,.5,k)
    +2.4*band(u-.6,.084,k+.02)*band(v+.13,.69,k)
    +2.6*band(u-.81,.016,k)*band(v+.14,.55,k)
    +2.*band(v+.71,.024,k)*band(u+.27,.45,k);
  return vec3(white)+tint*(.04+.44*bell(u-.25,.18)+1.7*bell(v+.35,.047))
    +vec3(.48,.71,1.)*1.6*band(u+.81,.03,k)*band(v+.16,.59,k);
}
float hash(vec2 p){vec3 v=fract(p.xyx*.1031);v+=dot(v,v.yzx+33.33);return fract((v.x+v.y)*v.z);}
vec3 lens(vec2 p){
  // Eight curved leaves rotate around the optical centre. The opening contracts on focus.
  vec2 q=p+vec2(.035,.023)-.045*motion.xy;
  float r=length(q),a=atan(q.y,q.x),k=motion.z;
  float phi=a+.45*k+.27*motion.x+1.45*r;
  float sector=fract(phi*4./PI);
  float aperture=(.214-.107*k+.023*motion.y)/cos((sector-.5)*PI/4.);
  float seam=repeatLine(phi*4./PI,.009);
  float arc=pow(.5+.5*cos(2.*a+.9),4.);
  vec3 c=vec3(.006,.021,.059)+vec3(.019,.14,.59)*smoothstep(.18,.44,r)*(.48+.42*cos(2.*a));
  c+=vec3(.047,.09,.24)*sector*(1.-smoothstep(.21,.39,r));
  c*=1.-.64*seam*(1.-smoothstep(.2,.44,r));
  c=mix(c,vec3(.001,.003,.013),edge(r-aperture));
  c+=vec3(.11,.16,.88)*(.71*bell(r-aperture,.009)+arc*bell(r-.313,.006));
  c+=vec3(.003,.46,1.2)*(1.8*arc*bell(r-.406,.033)+.7*bell(r-.412,.004));
  c+=vec3(.43,.045,.87)*bell(r-.466,.022)*(.5+.5*cos(3.*a)) +vec3(.0,.91,1.)*bell(r-.503,.006);
  vec2 u=p-vec2(.12,-.07)*motion.xy-.048*motion.xy;
  float x=u.x+.44*u.y;
  c+=vec3(.19,.62,1.)*2.6*band(x+.225,.067,.05)*band(u.y-.18,.043,.04);
  c+=vec3(2.8)*band(x+.225,.038,.024)*band(u.y-.198,.009,.015);
  c+=vec3(.08,.48,1.)*bell(length(p-vec2(.16,-.09)+motion.xy*.081),.061)
    +vec3(2.6)*bell(length(p-vec2(.16,-.09)+motion.xy*.081),.015);
  c+=vec3(.16,.035,.4)*bell(length(p+vec2(.17,.31)-motion.xy*.04),.075);
  return c;
}
void main(){
  vec3 n=normalize(N),eye=transpose(camera)*vec3(0.,0.,1.);
  vec2 p=local.xy;
  float a=atan(p.y,p.x),r=length(p),z=local.z;
  float grain=hash(floor(vec2(1831.,2341.)*(p+vec2(z,-z))))-.5;
  float face=smoothstep(.73,.98,n.z);
  vec3 warm=vec3(1.,.25,.017),cyan=vec3(.006,.45,1.);
  vec3 tint=optics?cyan:warm;
  if(mat==7 && abs(n.z)<.4){
    float freq=a*144.;
    n=normalize(n+vec3(-p.y,p.x,0.)*.47*sin(freq)*(1.-smoothstep(2.,5.,fwidth(freq))));
  }
  vec3 viewNormal=camera*n;
  float f=pow(1.-sat(dot(n,eye)),3.);
  vec3 R=reflect(vec3(0.,0.,-1.),viewNormal);
  vec3 E=lightbox(R,mat==1?.09:.016,tint);
  float light=sat(dot(viewNormal,normalize(vec3(-.41,.72,.61))));
  float axis=p.x-.48*p.y-.39*motion.x+.19*motion.y;
  float streak=.13+.83*bell(axis+.42,.23)+.43*bell(axis-.41,.2)+.62*bell(axis+.099,.039);
  float brush=.97+.045*grain+.025*sin(1300.*(optics?r:p.y));
  vec3 steel=(E*vec3(.43,.52,.66)*.84+vec3(.069,.082,.12)*(.47+light+streak)+vec3(.12)*f)*brush;
  vec3 gold=warm*(.095+.33*streak+.19*light)+E*(warm+.025)*.91+.18*E*f;
  // Broad highlights slide along the milled faces. The narrow return is the opposite softbox.
  float along=abs(n.x)>.7 ? p.y : p.x;
  float s=along+.31*motion.x+z*.21;
  float ribbon=.18+.65*bell(s+.38,.23)+1.24*bell(s+.31,.029)+.46*bell(s-.43,.11)+.8*bell(s-.57,.014);
  vec3 c=steel;
  if(mat==1){
    c=mix(steel,steel*(.13+.95*streak)+vec3(.016,.019,.028),face);
    if(!optics && abs(n.z)<.25) {
      // Machined vents and recessed screw seats on the two accessible edges.
      c=steel*(.09+.41*ribbon)+vec3(.026,.038,.066)*ribbon;
      float t=along;
      float h=z-sign(z)*.505;
      float d=length(vec2(abs(t)-.56,h));
      c=mix(c,vec3(.006,.009,.013),edge(d-.039));
      c+=vec3(.44,.48,.57)*bell(d-.038,.004);
      c+=vec3(.21,.26,.32)*edge(d-.019);
      c+=vec3(.24,.32,.42)*bell(h+.080,.003);
      float groove=edge(abs(t)-.31)*edge(abs(h)-.042);
      c=mix(c,vec3(.015,.024,.036)+vec3(.082)*repeatLine(t*30.,.15),groove*.77);
    }
  }
  if(mat==2)c=E*.124+vec3(.005,.008,.013);
  if(mat==3)c=E*.94+vec3(.075+.16*streak);
  if(mat==4)c=gold;
  if(mat==5)c=vec3(2.5,1.26,.064)+E*.1;
  if(mat==6){
    c=steel*(.12+.23*streak);
    if(n.z>.7){
      vec2 uv=p*vec2(1.36,-1.36)+.5;
      vec2 dd=vec2(.004,0.);
      float rr=texture(mark,uv).r;
      float bevel=texture(mark,uv+dd).r-texture(mark,uv-dd).r+
        texture(mark,uv-dd.yx).r-texture(mark,uv+dd.yx).r;
      c=mix(c,gold*1.65+warm*(.28+.54*streak),rr)+max(0.,bevel)*vec3(1.3,.83,.34);
      c*=1.-.45*max(0.,-bevel);
    }
  }
  if(mat==7)c=vec3(.012,.018,.029)+E*.15+vec3(.048)*repeatLine(a*144./(2.*PI),.14);
  if(mat==8){
    c=steel*(.062+.41*streak);
    float ticks=repeatLine(a*120./(2.*PI),.075)*edge(.807-r);
    ticks=max(ticks,repeatLine(a*24./(2.*PI),.034)*edge(.761-r));
    c=mix(c,vec3(1.34),ticks*edge(r-.857)*face);
    c+=vec3(.13,.19,.24)*face*(bell(r-.731,.0024)+bell(r-.754,.0018));
    c+=vec3(.62,.79,.9)*face*edge(abs(r-.714)-.008)*repeatLine(a*12./(2.*PI),.019);
    c+=cyan*edge(abs(a-.69)-.029)*edge(abs(r-.8)-.049);
  }
  if(mat==9)c=lens(p);
  if(mat==10)c=cyan*(.42+.66*streak)+E*vec3(.04,.37,.69);
  if(mat==11)c=steel*(.41+.68*streak)+vec3(.047);
  if(mat==12)c=gold*.48;
  if(mat==13){
    vec3 foil=vec3(.83,.136,.006)*(.24+.65*ribbon)+gold*(.048+.24*ribbon);
    c=mix(foil,gold*(.49+.49*streak)+warm*.19,face);
    c+=vec3(1.3,.45,.019)*bell(z+.063,.005);
  }
  if(mat>=20){
    float k=motion.z;
    vec3 jade=vec3(.002,.79,.235),mint=vec3(.16,1.,.67);
    vec3 box=lightbox(R,.037,mint);
    float u=p.x-.42*p.y+.26*motion.x-.16*motion.y;
    float gleam=bell(u+.47-1.12*k,.09)+.36*bell(u+.62-1.12*k,.024);
    if(mat==20)c=vec3(.002,.022,.024)+box*.052+mint*.05*repeatLine(a*196./(2.*PI),.20);
    if(mat==21)c=jade*(.16+.21*light+.09*streak)+box*vec3(.055,.39,.27)+mint*.19*f;
    if(mat==22)c=box*.69+vec3(.11,.18,.19)+vec3(.55,.85,.78)*(.6*streak+.33*gleam);
    if(mat==23)c=jade*(.46+.44*streak+.19*light)+vec3(.002,.021,.012)+jade*.18*bell(u+.18,.19)+vec3(.99,1.,.94)*((1.95-.93*k)*gleam+.55*bell(u-.39-.41*k,.052)+.16*bell(u+.05+k,.022)+k*(.21*bell(u+.5,.064)+.052*bell(u+.31,.024)));
    if(mat==24){
      vec2 uv=(p-vec2(.05,-.07)*(.9+k))/(1.814*(1.+.15*k))*vec2(1.,-1.)+.5;
      float shadow=textureLod(mark,uv,3.7+k*1.9).r;
      c=(vec3(.0015,.033,.024)+jade*(.018+.12*bell(r-.79,.037)+.034*streak))*(1.-.85*shadow);
      c+=mint*(.06+.14*k)*bell(r-.778,.004);
    }
    if(mat==25){
      float ticks=max(repeatLine(a*144./(2.*PI),.09)*edge(.893-r),repeatLine(a*24./(2.*PI),.032)*edge(.864-r));
      c=mix(vec3(.004,.084,.062)+mint*.032*streak,vec3(.61,1.,.88),ticks*edge(r-.929));
      c+=mint*bell(r-.851,.0025);
    }
    if(mat==26)c=mint*(1.15+k*.85)+box*.16;
  }else if(!optics){
    // Contact shade below adjacent plates, warm bounce from the centre insert.
    float shade=smoothstep(.39,.86,max(abs(p.x),abs(p.y)));
    if(z<.28 && n.z>.45)c*=mix(.31+.27*motion.z,1.,shade);
    c+=warm*(.065+.18*motion.z)*bell(world.z-.018,.18)*(.18+light);
    float pin=length(abs(p)-.602),seat=length(abs(p)-vec2(.353,.647));
    if(mat==1||mat==13){
      float shadow=1.-.65*bell(pin-.102,.029)-.54*bell(seat-.036,.013);
      c*=mix(1.,shadow,face);
      c+=vec3(.17,.22,.31)*face*bell(pin-.133,.0027);
      c+=vec3(.21,.25,.31)*face*bell(seat-.05,.002);
    }
    if(mat==3 && pin<.068 && abs(n.z)<.35){
      float contact=min(abs(world.z),abs(abs(world.z)-(.505+.31*motion.z)));
      c*=.21+.79*smoothstep(.08,.26,contact);
    }
  }
  c=max(vec3(0.),c)*(1.+.025*grain);
  c=clamp((c*(2.51*c+.03))/(c*(2.43*c+.59)+.14),0.,1.);
  outColor=vec4(pow(c,vec3(1./2.2)),1.);
}`
