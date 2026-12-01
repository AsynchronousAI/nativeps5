#version 450
// as Kyty's generated rect-list control stage: 3 control points in, 4 out (the 4th corner is inferred)
layout(vertices=4) out;
layout(location=0) in vec4 vCol[];
layout(location=0) out vec4 tCol[];
void main() {
  vec4 p = gl_InvocationID < 3 ? gl_in[min(gl_InvocationID, 2)].gl_Position
                               : gl_in[1].gl_Position + gl_in[2].gl_Position - gl_in[0].gl_Position;
  gl_out[gl_InvocationID].gl_Position = p;
  tCol[gl_InvocationID] = vCol[0];
  gl_TessLevelOuter[0] = 1.0; gl_TessLevelOuter[1] = 1.0; gl_TessLevelOuter[2] = 1.0; gl_TessLevelOuter[3] = 1.0;
  gl_TessLevelInner[0] = 1.0; gl_TessLevelInner[1] = 1.0;
}
