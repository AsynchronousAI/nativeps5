#version 450
layout(location=0) in vec2 inPos;
layout(location=0) out vec4 vCol;
void main() {
  int i = gl_InstanceIndex;
  vec2 c = (vec2(i % 4, i / 4) + 0.5) / 4.0 * 2.0 - 1.0;
  gl_Position = vec4(c + inPos * 0.25, 0.0, 1.0);
  vCol = vec4(1.0, float(i + 1) / 16.0, float(gl_VertexIndex) * 0.0, 1.0);
}
