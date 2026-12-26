#!/usr/bin/env bash
# Reproduce the measured 480.58 s derivative of the silent aerial clip.
# Usage: bash tests/prepare_hdr_benchmark.sh earth.mov flight.mp4
# Requires FFmpeg with libplacebo, Vulkan on NVIDIA, and Main10 NVENC.
set -eu
input=${1:?supply a local silent Dolby Vision 4K clip}
output=${2:?supply a new output .mp4 path}
format=$(ffprobe -v error -select_streams v:0 -show_entries stream=codec_name,width,height,r_frame_rate -of csv=p=0 "$input")
# Some ffprobe versions append a trailing field for Dolby Vision side data.
if [ "${format%,}" != 'hevc,3840,2160,30000/1001' ]; then
    echo 'This marker cadence requires UHD HEVC at 30000/1001 fps.' >&2
    exit 1
fi
work=$(mktemp -d)
trap 'rm -f "$work/marked.mp4"; rmdir "$work"' EXIT

# Each flash spans 5 frames. The corresponding burst begins at
# (30 + 60*n) * 1001/30000 s. Keep color conversion in 10-bit video.
tone='aevalsrc=0.12*sin(2*PI*997*t)*between(mod(t\,2.002)\,1.001\,1.161):s=48000'
box='x=iw*0.48:y=ih*0.48:w=iw*0.04:h=ih*0.04'
vf="hwupload,libplacebo=apply_dolbyvision=1:color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc:range=tv:format=yuv420p10le,hwdownload,format=yuv420p10le"
vf="$vf,drawbox=$box:color=black:t=fill,drawbox=$box:color=white:t=fill:enable='between(mod(n,60),30,34)',format=p010le"
ffmpeg -nostdin -n -v warning -stats -init_hw_device vulkan=vk:NVIDIA -filter_hw_device vk \
    -i "$input" -f lavfi -i "$tone" -map 0:v:0 -map 1:a -vf "$vf" \
    -c:v hevc_nvenc -preset p2 -profile:v main10 -b:v 14M -tag:v hvc1 \
    -color_trc smpte2084 -color_primaries bt2020 -colorspace bt2020nc -g 60 \
    -c:a aac -ac 2 -b:a 128k -t 480.58 \
    -movflags +frag_keyframe+empty_moov+default_base_moof "$work/marked.mp4"

# Compensate initial PTS in the fragmented intermediate. Recreate the audio
# with the final container's AAC priming metadata and leave video untouched.
offset=$(ffprobe -v error -select_streams v:0 -show_entries stream=start_time -of csv=p=0 "$work/marked.mp4")
ffmpeg -nostdin -n -v error -itsoffset "-$offset" -i "$work/marked.mp4" -f lavfi -i "$tone" \
    -map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -ac 2 -b:a 128k -shortest -t 480.58 \
    -movflags +faststart "$output"
ffprobe -v error -of compact -show_entries stream=codec_name,profile,start_time,duration,color_primaries,color_transfer "$output"
