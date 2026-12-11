import Std

namespace PMM

-- 假设物理内存共 64GiB = 16M 页 (2^24)，需要 2^24 / 8 = 2MiB 的位图
def MAX_FRAMES : Nat := 0x1000000
def BITMAP_SIZE : Nat := MAX_FRAMES / 8

structure PMMState where
  bitmap : Array UInt8                     -- 对应的 g_frame_bitmap
  total_frames : Nat                       -- 对应的 g_pmm.total_frames
  h_align : total_frames % 8 = 0           -- 不变量：frames取模8永远等于0
  h_size : bitmap.size = (total_frames / 8) -- 不变量：位图大小必须匹配总页数

theorem frame_index_lt_bitmap_size (s : PMMState)
  (frame : Nat) (h_frame : frame < s.total_frames) :
  frame / 8 < s.bitmap.size := by
    rw [s.h_size]
    have := s.h_align
    omega

def pmm_set_frame (state : PMMState) (frame : Nat) (used : Bool) : PMMState :=
  if h : frame < state.total_frames then
    let index := frame / 8
    let bit  := frame % 8
    let mask : UInt8 := 1 <<< bit.toUInt8

    let old := state.bitmap[index]'(frame_index_lt_bitmap_size state frame h)
    let new := if used then old ||| mask else old &&& ~~~mask

    {
      bitmap := Array.set state.bitmap index new
        (frame_index_lt_bitmap_size state frame h),
      total_frames := state.total_frames,
      h_align := state.h_align,
      h_size := by
        simp [Array.size_set, state.h_size]
    }
  else
    state

end PMM
