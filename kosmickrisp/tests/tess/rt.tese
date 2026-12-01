#version 450
layout(quads, equal_spacing, cw) in;
layout(location=0) in vec4 tCol[];
layout(location=0) out vec4 fCol;
void main() {
  float u = gl_TessCoord.x, v = gl_TessCoord.y;
  gl_Position = mix(mix(gl_in[0].gl_Position, gl_in[1].gl_Position, u), mix(gl_in[2].gl_Position, gl_in[3].gl_Position, u), v);
  fCol = tCol[0];
}
