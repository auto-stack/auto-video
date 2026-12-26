// Included alongside the patched presenter by tests/hdr_pixels.sh.
#[test]
fn validate_shader() {
    let module = naga::front::wgsl::parse_str(WGSL).expect("parse the video shader");
    naga::valid::Validator::new(
        naga::valid::ValidationFlags::all(),
        naga::valid::Capabilities::all(),
    )
    .validate(&module)
    .expect("validate the video shader");
}

// Independent double-precision reference for neutral gray. Chroma is zero,
// so the gamut matrix and desaturation leave this ramp unchanged.
fn expected_gray(code: u8, transfer: VideoTransfer) -> u8 {
    let u = f64::from(code) / 255.0;
    let reinhard = |nits: f64| nits / (nits + 100.0);
    let linear = match transfer {
        VideoTransfer::Pq => {
            let p = u.powf(32.0 / 2523.0);
            let base = (p - 3424.0 / 4096.0).max(0.0) / (2413.0 / 128.0 - 2392.0 / 128.0 * p);
            reinhard(10000.0 * base.powf(16384.0 / 2610.0))
        }
        VideoTransfer::Hlg => {
            let a = 0.17883277_f64;
            let b = 1.0 - 4.0 * a;
            let c = 0.5 - a * (4.0 * a).ln();
            let y = if u <= 0.5 {
                u * u / 3.0
            } else {
                (((u - c) / a).exp() + b) / 12.0
            };
            reinhard(1000.0 * y.powf(1.2))
        }
        VideoTransfer::Sdr => u.powf(2.4),
    };
    let srgb = if linear <= 0.0031308 {
        linear * 12.92
    } else {
        1.055 * linear.powf(1.0 / 2.4) - 0.055
    };
    (srgb * 255.0).round() as u8
}

#[test]
fn gray_ramp_matches_reference() {
    use wgpu::*;
    let (device, queue) = headless_device().expect("an offscreen wgpu adapter");
    let texture = |usage, format| {
        device.create_texture(&TextureDescriptor {
            label: None,
            size: Extent3d {
                width: 256,
                height: 1,
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: TextureDimension::D2,
            format,
            usage,
            view_formats: &[],
        })
    };
    let src = texture(
        TextureUsages::TEXTURE_BINDING | TextureUsages::COPY_DST,
        TextureFormat::Rgba8UnormSrgb,
    );
    let view = src.create_view(&Default::default());
    // rgb0 in libmpv leaves the fourth byte unspecified. Verify opaque output.
    let pixels: Vec<u8> = (0..=255u8).flat_map(|x| [x, x, x, 9]).collect();
    let layout = TexelCopyBufferLayout {
        offset: 0,
        bytes_per_row: Some(1024),
        rows_per_image: Some(1),
    };
    queue.write_texture(src.as_image_copy(), &pixels, layout, src.size());
    for fmt in [TextureFormat::Rgba8Unorm, TextureFormat::Rgba8UnormSrgb] {
        let mut presenter = VideoPresenter::new(&device, fmt);
        presenter.ensure_bound(&device, &view);
        let dst = texture(
            TextureUsages::RENDER_ATTACHMENT | TextureUsages::COPY_SRC,
            fmt,
        );
        let dst_view = dst.create_view(&Default::default());
        for transfer in [VideoTransfer::Pq, VideoTransfer::Hlg, VideoTransfer::Sdr] {
            let mut encoder = device.create_command_encoder(&Default::default());
            {
                let mut pass = encoder.begin_render_pass(&RenderPassDescriptor {
                    label: None,
                    color_attachments: &[Some(RenderPassColorAttachment {
                        view: &dst_view,
                        depth_slice: None,
                        resolve_target: None,
                        ops: Operations {
                            load: LoadOp::Clear(Color::BLACK),
                            store: StoreOp::Store,
                        },
                    })],
                    depth_stencil_attachment: None,
                    timestamp_writes: None,
                    occlusion_query_set: None,
                });
                pass.set_pipeline(&presenter.pipeline);
                pass.set_bind_group(0, presenter.bind_group.as_ref().unwrap(), &[]);
                let id = transfer as u32;
                pass.draw(0..3, id..id + 1);
            }
            let buffer = device.create_buffer(&BufferDescriptor {
                label: None,
                size: 1024,
                usage: BufferUsages::MAP_READ | BufferUsages::COPY_DST,
                mapped_at_creation: false,
            });
            encoder.copy_texture_to_buffer(
                dst.as_image_copy(),
                TexelCopyBufferInfo {
                    buffer: &buffer,
                    layout,
                },
                dst.size(),
            );
            let submission = queue.submit([encoder.finish()]);
            buffer
                .slice(..)
                .map_async(MapMode::Read, |result| result.unwrap());
            device
                .poll(PollType::Wait {
                    submission_index: Some(submission),
                    timeout: Some(std::time::Duration::from_secs(3)),
                })
                .expect("read back the rendered ramp");
            let data = buffer.slice(..).get_mapped_range();
            let mut max_diff = 0;
            let mut previous = 0;
            for (i, px) in data.chunks_exact(4).enumerate() {
                let expected = expected_gray(i as u8, transfer);
                max_diff = max_diff.max(px[0].abs_diff(expected));
                assert!(
                    px[0] >= previous,
                    "{fmt:?} {transfer:?} gray decreased at {i}"
                );
                previous = px[0];
                assert_eq!(px[3], 255);
                assert!(px[1].abs_diff(px[0]) <= 1 && px[2].abs_diff(px[0]) <= 1);
            }
            println!("{fmt:?} {transfer:?} gray ramp maximum error {max_diff}");
            assert!(max_diff <= 2);
        }
    }
}
