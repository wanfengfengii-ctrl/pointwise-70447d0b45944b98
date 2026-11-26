from monitor.mix import mix_samples


def check_first_frame(first_frame: int, sources: dict[str, list[str]]) -> dict:
    probe = {seat: index for index, seat in enumerate(sorted(sources), start=1)}
    values = {
        seat: mix_samples(probe[source] for source in sources[seat])
        for seat in probe
    }
    return {'frame': first_frame, 'source_samples': probe, 'values': values}
