fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut workload: u64 = 1_000_000;
    let mut i = 1;
    while i + 1 < args.len() {
        if args[i] == "--workload" {
            workload = args[i + 1].parse().unwrap_or(workload);
        }
        i += 1;
    }
    let mut state: u64 = 0;
    for _ in 0..workload {
        state = state
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
    }
    println!("workload={workload} checksum={state}");
}
